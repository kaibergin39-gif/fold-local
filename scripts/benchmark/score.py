"""Score diagnostic responses against the frozen key and export an anonymous review sheet."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
from statistics import median

if __package__:
    from .run import N, batches
else:
    from run import N, batches


def grade(text, key):
    # Reject incomplete or ambiguous mappings rather than guessing how to align answers.
    answers = text.split()
    if len(answers) != len(key) or not set(answers) <= set("ABCD"):
        return None
    return [answer == expected for answer, expected in zip(answers, key, strict=True)]


def score(directory, modes):
    fixtures = list(batches())
    assignments, report, review, mapping = {}, {}, [], []
    for mode in modes:
        records = []
        for batch, (prompt, key, categories) in enumerate(fixtures, 1):
            path = directory / f"{mode}-{batch}.json"
            record = json.loads(path.read_text())
            if (record["mode"] != mode or record["batch"] != batch
                    or record["prompt_sha256"] != hashlib.sha256(prompt.encode()).hexdigest()):
                raise ValueError(f"Trial {path} does not match the benchmark.")
            records.append(record)
        assignments[mode] = records

    totals = Counter()
    scores = {mode: Counter() for mode in modes}
    decisions = {mode: [] for mode in modes}
    invalid = Counter()
    for i, (prompt, key, categories) in enumerate(fixtures):
        totals.update(categories)
        order = list(modes)
        random.SystemRandom().shuffle(order)
        responses = [assignments[mode][i]["text"] for mode in order]
        mapping.append({"batch": i+1, "modes": order, "answer_key": key})
        review.append({"batch": i+1, "prompt": prompt, "responses": responses})
        # The scoring rule sees only a response and a key, not the mode or timing.
        outcomes = [grade(text, key) for text in responses]
        for mode, flags in zip(order, outcomes, strict=True):
            if flags is None:
                invalid[mode] += 1
                flags = [False] * len(key)
            decisions[mode].extend(flags)
            scores[mode].update(c for c, hit in zip(categories, flags, strict=True) if hit)

    for mode, records in assignments.items():
        mem = [row["footprint_mib"] for row in records if row.get("footprint_mib") is not None]
        times = [r["elapsed_s"] for r in records]
        if len(times) * N != 50:
            raise ValueError("Missing trials")
        report[mode] = {
            "correct": sum(scores[mode].values()), "total": sum(totals.values()),
            "invalid_batches": invalid[mode],
            "categories": {k: [scores[mode][k], count] for k, count in totals.items()},
            "median_first_content_s": median(row["first_s"] for row in records),
            "median_completion_s": median(times), "total_s": round(sum(times), 3),
            "peak_footprint_mib": max(mem, default=None), "batches_with_memory": len(mem),
        }
    if "quick" in report:
        baseline = report["quick"]
        for mode, values in report.items():
            if mode == "quick":
                continue
            pairs = Counter(zip(decisions["quick"], decisions[mode], strict=True))
            successes, total = values["categories"]["privacy"]
            values["vs_quick"] = {
                "gained": pairs[False, True],
                "lost": pairs[True, False],
                "both_correct": pairs[True, True],
                "both_wrong": pairs[False, False],
                "meets_screening_bar": (
                    values["correct"] >= baseline["correct"] + 5
                    and successes == total
                    and values["median_completion_s"] <= 1.1 * baseline["median_completion_s"]
                    and not baseline["invalid_batches"] and not values["invalid_batches"]
                ),
            }
    for name, result in (("blind", review), ("review-key", mapping), ("summary", report)):
        (directory / f"{name}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", nargs="+", choices=["quick", "think", "qwen"],
                        default=["quick", "think", "qwen"])
    parser.add_argument("--output", type=Path, default=Path(".tools/model-trials/results"))
    args = parser.parse_args()
    print(json.dumps(score(args.output, args.mode), indent=2))
