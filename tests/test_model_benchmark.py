"""Small offline checks for the optional office benchmark. No model or HTTP calls."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.benchmark import candidate, run, score


def write_batch(directory, mode, batch, prompt, answer, elapsed=1.0):
    record = {
        "mode": mode, "batch": batch,
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "text": answer, "first_s": 0.1, "elapsed_s": elapsed, "footprint_mib": 2048,
    }
    (directory / f"{mode}-{batch}.json").write_text(json.dumps(record))


class ModelBenchmarkTests(unittest.TestCase):
    def test_frozen_questions(self):
        digest = hashlib.sha256(run.CASES.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        self.assertEqual(digest, "230a07bf87af01f3a088e630951480a254e1ae97fca8a6241d25cf60d080537e")
        first = list(run.batches())
        self.assertEqual(first, list(run.batches()))
        self.assertEqual(len(first), 5)
        for prompt, key, categories in first:
            self.assertEqual(len(key), 10)
            self.assertEqual(len(categories), 10)
            self.assertIn("Do not call tools", prompt)

    def test_candidate_rejects_replaced_file_even_with_matching_size(self):
        name = "generation_config.json"
        size, _ = candidate.FILES[name]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / name
            path.write_bytes(b" " * size)
            self.assertFalse(candidate.verified(path, name))

    def test_invalid_batches_do_not_shift_the_key(self):
        key = list("ABCD")
        for invalid in ("A B C", "ABCD", "a b c d", "A B D C.", "A B C D X", "A B C E"):
            self.assertIsNone(score.grade(invalid, key))
        self.assertEqual(score.grade("A B D C", key), [True, True, False, False])

    def test_scoring_and_blinding(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory)
            for batch, (prompt, key, _) in enumerate(run.batches(), 1):
                write_batch(dest, "quick", batch, prompt, " ".join(key))
                write_batch(dest, "think", batch, prompt, "invalid")
            report = score.score(dest, ["quick", "think"])
            self.assertEqual(report["quick"]["correct"], 50)
            self.assertEqual(report["think"]["correct"], 0)
            self.assertEqual(report["think"]["invalid_batches"], 5)
            self.assertEqual(report["think"]["vs_quick"], {
                "gained": 0, "lost": 50, "both_correct": 0, "both_wrong": 0,
                "meets_screening_bar": False,
            })
            blind = json.loads((dest / "blind.json").read_text())
            mapping = json.loads((dest / "review-key.json").read_text())
            for prompt, order in zip(blind, mapping, strict=True):
                self.assertEqual(set(prompt), {"batch", "prompt", "responses"})
                self.assertEqual(prompt["responses"][order["modes"].index("think")], "invalid")

    def test_comparison_requires_matched_prompts_accuracy_privacy_and_speed(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory)
            for batch, (prompt, key, categories) in enumerate(run.batches(), 1):
                misses = key.copy()
                for i in [0, 1]:
                    misses[i] = "A" if key[i] != "A" else "B"
                write_batch(dest, "quick", batch, prompt, " ".join(misses))
                write_batch(dest, "think", batch, prompt, " ".join(key), 1.1)
                write_batch(dest, "qwen", batch, prompt, " ".join(key), 1.11)
            report = score.score(dest, ["quick", "think", "qwen"])
            self.assertTrue(report["think"]["vs_quick"]["meets_screening_bar"])
            self.assertFalse(report["qwen"]["vs_quick"]["meets_screening_bar"])
            privacy = categories.index("privacy")
            key[privacy] = "A" if key[privacy] != "A" else "B"
            write_batch(dest, "think", batch, prompt, " ".join(key))
            report = score.score(dest, ["quick", "think"])
            self.assertEqual(report["think"]["correct"], 49)
            self.assertFalse(report["think"]["vs_quick"]["meets_screening_bar"])
            write_batch(dest, "think", batch, "different prompt", " ".join(key))
            with self.assertRaisesRegex(ValueError, "does not match"):
                score.score(dest, ["quick", "think"])
