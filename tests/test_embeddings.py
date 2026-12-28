"""Integrity, offline execution and synthetic semantic retrieval for the local encoder."""
import hashlib
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import numpy as np

from assistant import embedding_weights as weights
from assistant import embeddings as emb


class InstallerTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(weights, "BASE", directory))
        self.raw = b"public synthetic bytes"
        self.weight = weights.Weight("onnx/model.onnx", len(self.raw), hashlib.sha256(self.raw).hexdigest())
        self.enterContext(patch.object(weights, "WEIGHTS", (self.weight,)))

    def test_explicit_install_checks_then_replaces_and_skips_valid_file(self):
        def download(cmd, check):
            self.assertTrue(check)
            self.assertIn(weights.REVISION, cmd[-1])
            self.assertTrue(cmd[-1].startswith("https://huggingface.co/"))
            dest = Path(cmd[cmd.index("-o") + 1])
            self.assertNotEqual(dest, self.weight.path)
            dest.write_bytes(self.raw)

        self.assertFalse(emb.installed())
        with patch.object(weights.subprocess, "run", side_effect=download) as curl:
            weights.install(self.weight)
            weights.install(self.weight)
        curl.assert_called_once()
        self.assertTrue(emb.installed())
        self.assertEqual(emb._read(self.weight), self.raw)

    def test_wrong_digest_does_not_replace_existing_file_or_load_bytes(self):
        previous = b"x" * len(self.raw)
        self.weight.path.write_bytes(previous)

        def download(cmd, check):
            Path(cmd[cmd.index("-o") + 1]).write_bytes(b"y" * len(previous))

        with self.assertRaises(emb.EmbeddingUnavailable):
            emb._read(self.weight)
        with patch.object(weights.subprocess, "run", side_effect=download), self.assertRaises(SystemExit):
            weights.install(self.weight)
        self.assertEqual(self.weight.path.read_bytes(), previous)
        self.assertEqual(list(weights.BASE.iterdir()), [self.weight.path])

    def test_inference_never_downloads_or_returns_sensitive_error_text(self):
        with patch.object(emb, "_load", side_effect=OSError("private local path")), \
                patch.object(weights, "install") as installer:
            with self.assertRaises(emb.EmbeddingUnavailable) as failure:
                emb.encode(["private user input"])
            self.assertNotIn("private", str(failure.exception))
            self.assertEqual(emb.encode([]).shape, (0, 384))
            installer.assert_not_called()


class WindowTests(unittest.TestCase):
    def test_dense_inputs_cover_every_token(self):
        for size in (1, 488, 510, 511, 988, 989, 1250, 24000):
            with self.subTest(size=size):
                windows = list(emb._windows(list(range(size)), 510))
                self.assertEqual([*dict.fromkeys(v for w in windows for v in w)], list(range(size)))
                self.assertTrue(all(0 < len(w) <= 510 for w in windows))
                for first, second in zip(windows, windows[1:]):
                    self.assertEqual(first[-32:], second[:32])

    def test_non_finite_or_zero_results_do_not_reach_retrieval(self):
        for value in (0, np.inf, np.nan):
            with self.assertRaises(emb.EmbeddingUnavailable):
                emb._normalize(np.full((1, 384), value, dtype=np.float32))


@unittest.skipUnless(emb.installed(), "Install the local embedding model with Setup.command")
class SemanticTests(unittest.TestCase):
    def test_paraphrases_score_higher_than_unrelated_text_offline(self):
        passages = [
            "The company will relocate its headquarters to a new building in July.",
            "Employees are entitled to twenty days of annual leave each year.",
            "A faulty battery was replaced at no charge under the warranty.",
            "All hotel and rail receipts should be submitted to Mira in accounting.",
            "I prefer British English spelling and direct, concise emails.",
        ]
        queries = [
            "Was fixing the broken power cell free?",
            "How much vacation do I get?",
            "Draft a note to my team in my usual style",
            "How do I claim travel expenses?",
            "When do we move offices?",
        ]
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network")), \
                patch("subprocess.run", side_effect=AssertionError("unexpected command")):
            matrix = emb.encode(passages)
            results = emb.encode(queries, query=True) @ matrix.T
            noise = emb.encode(["Explain quantum mechanics"], query=True) @ matrix.T
        self.assertEqual(matrix.shape, (5, 384))
        self.assertEqual(matrix.dtype, np.float32)
        np.testing.assert_allclose(np.linalg.norm(matrix, axis=1), 1.0, atol=1e-6)
        np.testing.assert_array_equal(results.argmax(axis=1), [2, 1, 4, 3, 0])
        self.assertGreater(float(results.max(axis=1).min()), float(noise.max()) + .04)

    def test_concurrent_batches_remain_independent_with_long_and_short_inputs(self):
        texts = ["Project deadline", "The first release ships on Friday.", "世界" * 625, "Customer orders and returns"]
        singles = np.vstack([emb.encode([s]) for s in texts])
        with ThreadPoolExecutor(max_workers=3) as pool:
            batches = list(pool.map(emb.encode, [texts, texts[::-1], texts]))
        for i, batch in enumerate(batches):
            ordered = batch[::-1] if i == 1 else batch
            # Dynamic quantization can differ very slightly by batch.
            self.assertTrue(np.all(np.sum(ordered * singles, axis=1) > .99))
            self.assertTrue(np.isfinite(batch).all())
        np.testing.assert_allclose(batches[0], batches[2], atol=1e-6)
