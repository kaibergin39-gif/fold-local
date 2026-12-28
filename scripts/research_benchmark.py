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
    if re.fullmatch(r"https://[^\s<>]+", url):
        return (urlsplit(url).hostname or "").removeprefix("www.")
    return ""


def assess(text, sources, topic=""):
    """Check links, breadth and report shape. Neither host diversity nor word count proves accuracy."""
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
    gap = CITE.sub("", limitations[0]).strip() if limitations else ""
    findings = sections.get("key findings", [])
    findings_text = [" ".join(re.findall(r"\w+", CITE.sub("", line).casefold())) for line in findings]
    unique = {line for line, raw in zip(findings_text, findings) if len(line.split()) >= 3 and references(raw)}
    ids = references(text)
    available = {i: s for i, s in enumerate(sources, 1) if s.get("excerpt", "").strip() and site(s)}
    cited = [s for i, s in available.items() if i in ids]
    hosts = sorted({site(s) for s in cited})
    checks = {
        "no_fallback": not re.search(r"evidence digest|writing step took too long|couldn.t verify the generated report",
                                     text, re.I),
        "cited_answer": bool(references(lead) and len(CITE.sub("", lead).split()) >= 4),
        "cited_findings": len(unique) >= 2 and all(references(line) for line in findings),
        "comparison": len(references(comparison)) >= 2 and len(comparison.split()) >= 6,
        "limitations": bool(gap and gap.casefold().rstrip("?. ") != topic.casefold().rstrip("?. ")),
        "links": bool(ids) and ids <= available.keys(),
        "multiple_hosts": len(hosts) >= 2,
        "page_cited": any(s.get("read") for s in cited),
    }
    return {
        "failed": [check for check, ok in checks.items() if not ok],
        "words": len(re.findall(r"\w+", CITE.sub("", text))),
        "cited_findings": len(unique), "sources": len(sources), "citations": sorted(ids),
        "pages_read": sum(bool(s.get("read")) for s in sources),
        "pages_cited": sum(bool(s.get("read")) for s in cited), "hosts_cited": hosts,
        "unresolved": "### Unresolved comparison" in text,
    }


def export(topic, text, sources):
    rows, definitions = [], []
    cited = references(text)
    for i, source in enumerate(sources, 1):
        kind = "Page read" if source["read"] else "Search excerpt"
        link = "<" + source["url"] + ">" if site(source) else "Invalid link"
        rows.append(f"{i}. {link} · {kind}")
        if i in cited and site(source):
            definitions.append(f"[{i}]: {link}")
    question = re.sub(r"([<>\[\]*_#`])", r"\\\1", topic)
    return (f"# Fold research\n\n{question}\n\n{text}\n\n## Sources\n\n" + "\n".join(rows)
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
              **assess(text, sources, job["topic"])}
    if error:
        result["failed"].append(error)
    if not usage["searches"] or usage["pages"] < result["pages_read"]:
        result["failed"].append("missing usage")
    (directory / f"{name}.md").write_text(export(job["topic"], text, sources), encoding="utf-8")
    (directory / f"{name}.sources.json").write_text(json.dumps(sources, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="\n".join(f"{n}   {q}" for n, q in EXAMPLES.items()),
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", action="append", choices=EXAMPLES, help="Repeat to select examples. Default is all.")
    parser.add_argument("--topic", action="append", help="Custom public question. Keep private details out.")
    parser.add_argument("--searches", type=int, default=2, choices=range(1, 5))
    parser.add_argument("--pages", type=int, default=4, choices=range(1, 9))
    parser.add_argument("--approve-web", action="store_true", help="Allow the selected budgets per topic on public sites.")
    args = parser.parse_args()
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
        result = run(directory, name, job)
        results.append(result)
        (directory / "summary.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        status = ", ".join(result["failed"]) or "structural checks passed"
        print(f"{name} {result['elapsed_s']:.1f}s  {result['words']} words  {result['pages_cited']} pages cited  {status}",
              flush=True)
    return int(any(r["failed"] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
