"""Offline checks for the optional research benchmark. No Fold process or network needed."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import research_benchmark as benchmark


SOURCES = [
    {"url": "https://morning.example/boats", "read": True, "excerpt": "Morning ferries leave from Pier A."},
    {"url": "https://evening.example/boats", "read": False, "excerpt": "Evening ferries leave from Pier B."},
]
REPORT = """Ferry departure points change by time of day. [1] [2]

### Key findings

- Morning ferries leave from Pier A. [1]
- Evening ferries leave from Pier B. [2]

### How the sources compare

The morning departure uses a different pier from the evening one. [1] [2]

### What remains uncertain

Where do holiday ferries leave from? [1]
"""

PAGES = [dict(s, read=True) for s in SOURCES]


def deep_report(size=80):
    # Six deterministic, distinct paragraphs. Control the exact length of the
    # prose separately from the citations, heading labels and limitations.
    sections = ["### Executive summary", "The service uses two different piers across the day. [1] [2]"]
    for label in ["Departures", "Landings", "Connections"]:
        sections.append(f"### {label}")
        for i in [1, 2]:
            sections.append(f"{label} " + "ferry " * (size - 2) + f"route{i}. [{i}]")
    sections.extend(["### How the sources compare",
                     "Morning ferries use Pier A and evening services depart from Pier B. [1] [2]",
                     "### What remains uncertain", "Neither timetable covers holiday travel."])
    return "\n\n".join(sections)


class ResearchBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))
        self.enterContext(patch.object(benchmark, "HTTPConnection", side_effect=AssertionError("unexpected network")))

    def test_quality_checks(self):
        question = "Where do holiday ferries leave from?"
        self.assertIn("limitations", benchmark.assess(REPORT, SOURCES, question)["failed"])
        for prefix in ("", "### Unresolved comparison\n\nNo data for holiday departures.\n\n"):
            self.assertEqual(benchmark.assess(prefix + REPORT, SOURCES)["failed"], [])
        for report, check in (
            ("The local writing step took too long.\n\n" + REPORT, "no_fallback"),
            (REPORT + "\n## Evidence digest", "no_fallback"),
            (REPORT.replace("[2]", "[3]"), "links"),
            (REPORT.replace("day. [1] [2]", "day."), "cited_answer"),
            (REPORT.replace("Pier A. [1]", "Pier A."), "cited_findings"),
            (REPORT.replace("Evening", "Morning").replace("Pier B", "Pier A"), "cited_findings"),
            (REPORT.replace("one. [1] [2]", "one. [1]"), "comparison"),
            (REPORT.split("### What remains")[0], "limitations"),
        ):
            with self.subTest(check=check):
                self.assertIn(check, benchmark.assess(report, SOURCES)["failed"])

    def test_snippets_empty_excerpts_and_host_aliases(self):
        for sources, check in (
            ([dict(s, read=False) for s in SOURCES], "page_cited"),
            ([SOURCES[0], dict(SOURCES[1], url="https://www.morning.example")], "multiple_hosts"),
            ([dict(SOURCES[0], excerpt=" "), SOURCES[1]], "links"),
            ([dict(SOURCES[0], url="file:///tmp/no"), SOURCES[1]], "links"),
        ):
            with self.subTest(check=check):
                self.assertIn(check, benchmark.assess(REPORT, sources)["failed"])

    def test_opt_in_and_explicit_budget(self):
        with patch("sys.argv", ["research_benchmark.py", "--case", "mlx"]), self.assertRaises(SystemExit):
            benchmark.main()
        with patch("sys.argv", ["research_benchmark.py", "--approve-web", "--searches", "5"]), self.assertRaises(SystemExit):
            benchmark.main()
        with patch("sys.argv", ["benchmark", "--deep"]), self.assertRaises(SystemExit):
            benchmark.main()

    def test_deep_report_depth_and_citations(self):
        long = deep_report()
        metrics = benchmark.assess(long, PAGES, deep=True)
        self.assertEqual(metrics["failed"], [])
        self.assertEqual(metrics["section_words"], {"departures": 160, "landings": 160, "connections": 160})
        self.assertEqual(metrics["words"], 501)
        self.assertEqual(metrics["cited_paragraphs"], 8)
        self.assertIn("page_cited", benchmark.assess(long, SOURCES, deep=True)["failed"])
        for report, check in (
            (REPORT, "outline"),
            (deep_report(79) + " additional information" * 50, "depth"),
            (long.replace("### Connections", "### Landings"), "body_sections"),
            (long.replace("Landings ferry", "Departures ferry"), "distinct_paragraphs"),
            (long.replace("day. [1] [2]", "day."), "cited_answer"),
            (long.replace("route1. [1]", "route1.", 1), "cited_paragraphs"),
            (long.replace("[1]", "[8]", 1), "links"),
            (long.replace("B. [1] [2]", "B. [1]"), "comparison"),
            (long.split("### What remains")[0], "limitations"),
            (long + "\n\n### Research limits\n\nSections omitted.", "no_fallback"),
            (long + "\n\n## Evidence digest", "no_fallback"),
        ):
            with self.subTest(check=check):
                self.assertIn(check, benchmark.assess(report, PAGES, deep=True)["failed"])

    def test_deep_defaults_streaming_and_overrides(self):
        report = deep_report()
        stream = [{"usage": {"searches": 2, "pages": 2}, "sources": PAGES},
                  {"text": report[:145]}, {"text": report[145:]}, {"done": True}]
        for options, searches, pages in [([], 4, 8), (["--pages", "3", "--searches", "2"], 2, 3)]:
            root = Path(self.enterContext(tempfile.TemporaryDirectory()))
            args = ["benchmark", "--approve-web", "--deep", "--topic", "Ferry service", *options]
            with (patch.object(benchmark, "ROOT", root), patch("sys.argv", args),
                  patch.object(benchmark, "monotonic", side_effect=[0, 5, 23, 410, 410, 410]),
                  patch.object(benchmark, "events", return_value=(e for e in stream)) as events):
                self.assertEqual(benchmark.main(), 0)
            events.assert_called_once_with({"topic": "Ferry service", "approved": True, "mode": "deep",
                                            "searches": searches, "pages": pages})
            directory, = root.iterdir()
            result, = json.loads((directory / "summary.json").read_text())
            self.assertEqual(result["elapsed_s"], 410)
            self.assertEqual(result["first_text_s"], 23)
            markdown = (directory / "topic-1.md").read_text()
            self.assertTrue(markdown.startswith("# Fold Deep Research"))
            self.assertIn(report, markdown)
            self.assertIn("[2]: <https://evening.example/boats>", markdown)

    def test_export_escapes_topic_and_drops_invalid_links(self):
        for url in ["https://[", "https://user@boats.example", "file:///tmp/no", "https://boats.example/a\nb"]:
            sources = [dict(PAGES[0], url=url)]
            markdown = benchmark.export("Timetable\n[1]: <example>", "Example [1]", sources, deep=True)
            self.assertNotIn(url, markdown)
            self.assertNotIn("\n[1]:", markdown)
            self.assertIn("1. Invalid link", markdown)

    def test_stream_timing_and_local_artifacts(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        stream = [
            {"progress": {"label": "Planning searches"}},
            {"progress": {"label": "Comparing sources"}, "usage": {"searches": 1, "pages": 2}},
            {"sources": SOURCES}, {"text": REPORT[:20]}, {"text": REPORT[20:]}, {"done": True},
        ]
        args = ["benchmark", "--approve-web", "--topic", "Public ferries", "--searches", "1", "--pages", "2"]
        with (patch.object(benchmark, "ROOT", root), patch("sys.argv", args),
              patch.object(benchmark, "monotonic", side_effect=[0, 1, 5, 6, 8, 9, 10, 10]),
              patch.object(benchmark, "events", return_value=(e for e in stream)) as events):
            self.assertEqual(benchmark.main(), 0)
        events.assert_called_once_with({"topic": "Public ferries", "approved": True, "searches": 1, "pages": 2})
        directory, = root.iterdir()
        report, = json.loads((directory / "summary.json").read_text())
        self.assertEqual([p["duration_s"] for p in report["phases"]], [4, 5])
        self.assertEqual(report["elapsed_s"], 10)
        self.assertEqual(report["citations"], [1, 2])
        self.assertEqual(report["pages_cited"], 1)
        self.assertEqual(json.loads((directory / "topic-1.sources.json").read_text()), SOURCES)
        markdown = (directory / "topic-1.md").read_text()
        self.assertIn(REPORT, markdown)
        self.assertIn("2. <https://evening.example/boats> · Search excerpt", markdown)
        self.assertIn("[2]: <https://evening.example/boats>", markdown)

    def test_premature_end_or_overspending_fails_even_with_a_report(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        job = {"topic": "Public ferries", "approved": True, "searches": 1, "pages": 2}
        good = {"text": REPORT, "sources": SOURCES, "usage": {"searches": 1, "pages": 2}}
        for stream, reason in (([good], "Incomplete Fold result"),
                               ([good, {"usage": {"pages": 3}}, {"done": True}], "Approved budget exceeded")):
            with patch.object(benchmark, "events", return_value=(e for e in stream)):
                self.assertIn(reason, benchmark.run(root, "trial", job)["failed"])
