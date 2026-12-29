"""Time real Fold research jobs and check their structure. Inspect cited passages by hand for accuracy."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import re
import tempfile
from time import monotonic
from urllib.parse import urlsplit


EXAMPLES = {
    "mlx": "How do MLX and Core ML compare for on-device machine learning on Apple silicon?",
    "heat": "How do heat pumps work in cold climates?",
    "sqlite": "Compare SQLite and PostgreSQL for a small web application.",
}
ROOT = Path(__file__).resolve().parents[1] / ".tools" / "research-benchmark"
CITE = re.compile(r"\[(\d+)\]")


def references(text):
    return {int(i) for i in CITE.findall(text)}


def site(source):
    url = source["url"]
    if re.fullmatch(r"https://[^\s<>\\]+", url) and url.isprintable():
        try:
            parts = urlsplit(url)
            if parts.username is None and parts.port in (None, 443):
                return (parts.hostname or "").removeprefix("www.")
        except ValueError:
            pass
    return ""


def _words(text):
    return re.findall(r"\w+", CITE.sub("", text).casefold())


def _deep_sections(text):
    """Keep Markdown paragraphs intact, including wrapped lines. Count a list item separately."""
    blocks = re.split(r"^###\s+([^\n]+)$", text, flags=re.M)
    sections = {}
    headings = []
    for label, body in zip(blocks[1::2], blocks[2::2]):
        heading = label.strip().casefold()
        headings.append(heading)
        paragraphs = re.split(r"\n\s*\n|\n(?=[-*] )", body.strip())
        sections[heading] = [p for p in paragraphs if p.strip()]
    summary = sections.pop("executive summary", [])
    comparison = sections.pop("how the sources compare", [])
    limitations = sections.pop("what remains uncertain", [])
    sections.pop("unresolved comparison", None)
    sections.pop("research limits", None)
    counts = {h: len(_words(" ".join(ps))) for h, ps in sections.items()}
    prose = summary + [p for ps in sections.values() for p in ps] + comparison
    paragraphs = [tuple(_words(p)) for p in prose]
    unique = set(paragraphs)
    words = sum(map(len, unique))
    checks = {
        "outline": (not blocks[0].strip() and headings[:1] == ["executive summary"]
                    and len(headings) == len(set(headings))
                    and headings[-2:] == ["how the sources compare", "what remains uncertain"]),
        "body_sections": sum(n >= 60 for n in counts.values()) >= 3,
        "cited_paragraphs": bool(prose) and all(paragraphs) and all(map(references, prose)),
        "distinct_paragraphs": len(unique) == len(prose),
        "depth": words >= 500,
    }
    stats = {"section_words": counts, "cited_paragraphs": sum(bool(references(p)) for p in prose), "words": words}
    return " ".join(summary), " ".join(comparison), limitations, checks, stats


def _standard_sections(text):
    # A missing comparison field can be flagged before the answer. Count only the answer.
    body = re.sub(r"^### Unresolved comparison\n\n[^\n]+\n\n", "", text)
    sections = {"lead": []}
    section = "lead"
    for line in body.splitlines():
        if match := re.match(r"^#{1,4}\s+(.+)$", line):
            section = match[1].casefold().strip()
        elif line.strip():
            sections.setdefault(section, []).append(line.strip())
    lead = " ".join(sections["lead"] + sections.get("answer", []))
    comparison = " ".join(sections.get("how the sources compare", []))
    limitations = sections.get("what remains uncertain", [])
    findings = sections.get("key findings", [])
    findings_text = [" ".join(_words(line)) for line in findings]
    unique = {line for line, raw in zip(findings_text, findings) if len(line.split()) >= 3 and references(raw)}
    checks = {"cited_findings": len(unique) >= 2 and all(references(line) for line in findings)}
    return lead, comparison, limitations, checks, {"cited_findings": len(unique), "words": len(_words(text))}


def assess(text, sources, topic="", *, deep=False):
    """Check links, breadth and report shape. Neither host diversity nor word count proves accuracy."""
    parse = _deep_sections if deep else _standard_sections
    lead, comparison, limitations, criteria, stats = parse(text)
    gap = CITE.sub("", limitations[0]).strip() if limitations else ""
    ids = references(text)
    available = {i: s for i, s in enumerate(sources, 1) if s.get("excerpt", "").strip() and site(s)}
    cited = [s for i, s in available.items() if i in ids]
    hosts = sorted({site(s) for s in cited})
    pages = sum(bool(s.get("read")) for s in cited)
    checks = {
        **criteria,
        "no_fallback": not re.search(r"evidence digest|writing step took too long|couldn.t verify the generated report"
                                     r"|^#{1,4} (?:partial report|research notes|research limits)\b",
                                     text, re.I | re.M),
        "cited_answer": bool(references(lead) and len(CITE.sub("", lead).split()) >= 4),
        "comparison": len(references(comparison)) >= 2 and len(_words(comparison)) >= 6,
        "limitations": bool(gap and gap.casefold().rstrip("?. ") != topic.casefold().rstrip("?. ")),
        "links": bool(ids) and ids <= available.keys(),
        "multiple_hosts": len(hosts) >= 2,
        "page_cited": pages >= (2 if deep else 1),
    }
    return {
        "failed": [check for check, ok in checks.items() if not ok],
        **stats, "sources": len(sources), "citations": sorted(ids),
        "pages_read": sum(bool(s.get("read")) for s in sources),
        "pages_cited": pages, "hosts_cited": hosts,
        "unresolved": ("### Unresolved comparison" in text or
                       "The selected evidence did not establish the following comparison details" in text),
    }


def export(topic, text, sources, *, deep=False):
    rows, definitions = [], []
    cited = references(text)
    for i, source in enumerate(sources, 1):
        kind = "Page read" if source["read"] else "Search excerpt"
        link = "<" + source["url"] + ">" if site(source) else "Invalid link"
        rows.append(f"{i}. {link} · {kind}")
        if i in cited and site(source):
            definitions.append(f"[{i}]: {link}")
    question = re.sub(r"([\\<>\[\]*_#`])", r"\\\1", " ".join(topic.split()))
    title = "Fold Deep Research" if deep else "Fold research"
    return (f"# {title}\n\n{question}\n\n{text}\n\n## Sources\n\n" + "\n".join(rows)
            + "\n\nSearch via [Mwmbl](https://developer.mwmbl.org/terms/) · CC BY-NC-SA 4.0\n\n"
            + "\n".join(definitions) + "\n")


def events(job):
    # A direct loopback connection ignores proxy credentials and never follows redirects.
    with closing(HTTPConnection("127.0.0.1", 8765, timeout=300)) as conn:
        conn.request("GET", "/api/status")
        status = json.loads(conn.getresponse().read())
        if status.get("app") != "fold" or status.get("state") != "ready":
            raise RuntimeError("Start Fold and wait until it is ready.")
        conn.request("POST", "/api/research", json.dumps(job), {"X-Fold": "1", "Content-Type": "application/json"})
        with conn.getresponse() as response:
            if response.status != 200:
                raise RuntimeError(f"Local Fold returned HTTP {response.status}")
            for line in response:
                yield json.loads(line)


def run(directory, name, job):
    start = monotonic()
    deep = job.get("mode") == "deep"
    first_text = None
    phases, sources, text, error = [], [], "", ""
    usage = {"searches": 0, "pages": 0}
    try:
        with closing(events(job)) as stream:
            for event in stream:
                elapsed = round(monotonic() - start, 3)
                for key in usage:
                    usage[key] = max(usage[key], event.get("usage", {}).get(key, 0))
                    if usage[key] > job[key]:
                        raise RuntimeError("Approved budget exceeded")
                if progress := event.get("progress"):
                    phases.append({"start_s": elapsed, **progress})
                    print(f"{name} {elapsed:6.1f}s  {progress['label']}", flush=True)
                sources = event.get("sources", sources)
                if first_text is None and event.get("text", "").strip():
                    first_text = elapsed
                text += event.get("text", "")
                if event.get("error"):
                    raise RuntimeError(event["error"])
                if event.get("done"):
                    break
            else:
                raise RuntimeError("Incomplete Fold result")
    except (OSError, RuntimeError, HTTPException, ValueError) as exc:
        error = str(exc) or type(exc).__name__
    elapsed = round(monotonic() - start, 3)
    for phase, end in zip(phases, [p["start_s"] for p in phases[1:]] + [elapsed]):
        phase["duration_s"] = round(end - phase["start_s"], 3)
    result = {"case": name, "job": job, "elapsed_s": elapsed, "usage": usage, "phases": phases,
              "first_text_s": first_text, **assess(text, sources, job["topic"], deep=deep)}
    if error:
        result["failed"].append(error)
    if not usage["searches"] or usage["pages"] < result["pages_read"]:
        result["failed"].append("missing usage")
    markdown = export(job["topic"], text, sources, deep=deep)
    (directory / f"{name}.md").write_text(markdown, encoding="utf-8")
    (directory / f"{name}.sources.json").write_text(json.dumps(sources, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="\n".join(f"{n}   {q}" for n, q in EXAMPLES.items()),
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", action="append", choices=EXAMPLES, help="Repeat to select examples. Default is all.")
    parser.add_argument("--topic", action="append", help="Custom public question. Keep private details out.")
    parser.add_argument("--deep", action="store_true", help="Run Deep Research and check long-form reports.")
    parser.add_argument("--searches", type=int, choices=range(1, 5), help="Default 2, or 4 for Deep Research.")
    parser.add_argument("--pages", type=int, choices=range(1, 9), help="Default 4, or 8 for Deep Research.")
    parser.add_argument("--approve-web", action="store_true", help="Allow the selected budgets per topic on public sites.")
    args = parser.parse_args()
    args.searches = args.searches or (4 if args.deep else 2)
    args.pages = args.pages or (8 if args.deep else 4)
    selected = {name: EXAMPLES[name] for name in args.case or []}
    selected.update({f"topic-{i}": q for i, q in enumerate(args.topic or [], 1)})
    selected = selected or EXAMPLES
    if len(selected) > 6:
        parser.error("Choose up to six topics per run.")
    print(f"At most {args.searches} searches and {args.pages} page reads per topic on public sites.")
    for name, topic in selected.items():
        print(name, topic)
    if not args.approve_web:
        parser.error("No requests made. Review the topics and add --approve-web to proceed.")

    ROOT.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-"), dir=ROOT))
    print(directory, flush=True)
    results = []
    for name, topic in selected.items():
        job = {"topic": topic, "approved": True, "searches": args.searches, "pages": args.pages}
        if args.deep:
            job["mode"] = "deep"
        result = run(directory, name, job)
        results.append(result)
        (directory / "summary.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        status = ", ".join(result["failed"]) or "structural checks passed"
        print(f"{name} {result['elapsed_s']:.1f}s  {result['words']} words  {result['pages_cited']} pages cited  {status}",
              flush=True)
    return int(any(r["failed"] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
