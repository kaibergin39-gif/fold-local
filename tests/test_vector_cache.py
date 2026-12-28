"""Disposable project vectors with real temporary vaults, no model or network."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from assistant import vector_cache
from assistant.vault import Vault, uid


class CacheTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.vault = Vault(root / "test.fold")
        self.folder = root / "test.fold.vectors"
        self.secret = "Disposable test passphrase"
        await self.vault.unlock(self.secret, True)
        self.addCleanup(self.vault.lock)
        self.doc = uid()
        self.model = "example-pinned-model"
        self.texts = ["Confidential budget in Zürich", "Next year’s expenses"]
        rows = np.random.default_rng(42).standard_normal((2, 384), dtype=np.float32)
        self.rows = rows / np.linalg.norm(rows, axis=1, keepdims=True)

    def write(self, doc=None, rows=None):
        vector_cache.write(self.vault, doc or self.doc, self.model, self.texts,
                           self.rows if rows is None else rows)

    def read(self, doc=None):
        return vector_cache.read(self.vault, doc or self.doc, self.model, self.texts)

    async def test_round_trip_across_lock_preserves_archive_and_confidentiality(self):
        original = self.vault.path.read_bytes()
        self.assertIsNone(self.read())
        self.assertFalse(self.folder.exists())
        self.write()
        entry, = self.folder.iterdir()
        self.assertNotIn(self.doc, entry.name)
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(entry.stat().st_mode & 0o777, 0o600)
        ciphertext = entry.read_bytes()
        for field in [self.doc, self.model, self.secret, *self.texts]:
            self.assertNotIn(field.encode(), ciphertext)
        self.assertNotIn(self.rows.astype("<f2").tobytes()[:32], ciphertext)
        self.write()
        self.assertNotEqual(ciphertext, entry.read_bytes())
        self.vault.lock()
        self.assertIsNone(self.read())
        self.write(rows=self.rows[::-1])
        await self.vault.unlock(self.secret, False)
        restored = self.read()
        self.assertEqual(restored.dtype, np.float32)
        np.testing.assert_allclose(restored, self.rows, atol=1e-4)
        np.testing.assert_allclose(np.linalg.norm(restored, axis=1), 1.0, atol=1e-6)
        self.assertEqual(original, self.vault.path.read_bytes())

    async def test_content_order_model_and_boundaries_must_match(self):
        self.write()
        first, second = self.texts
        for passages in ([first], [second, first], [first, "New expenses"],
                         [first + second[:2], second[2:]]):
            self.assertIsNone(vector_cache.read(self.vault, self.doc, self.model, passages))
        self.assertIsNone(vector_cache.read(self.vault, self.doc, "revised-model", self.texts))
        self.assertIsNone(self.read(doc=uid()))
        self.assertIsNotNone(self.read())

    async def test_misplaced_and_damaged_entries_are_misses(self):
        self.write()
        entry, = self.folder.iterdir()
        another = uid()
        self.write(doc=another)
        second, = set(self.folder.iterdir()) - {entry}
        second.write_bytes(entry.read_bytes())
        self.assertIsNone(self.read(another))
        entry.write_bytes(b"truncated")
        self.assertIsNone(self.read())
        self.write()
        self.assertIsNotNone(self.read())
        entry.write_bytes(bytes(entry.stat().st_size))
        self.assertIsNone(self.read())

    async def test_separate_vault_does_not_reuse_another_vaults_rows(self):
        self.write()
        entry, = self.folder.iterdir()
        other = Vault(self.vault.path.with_name("another.fold"))
        await other.unlock(self.secret, True)
        self.addCleanup(other.lock)
        vector_cache.write(other, self.doc, self.model, self.texts, self.rows)
        other_entry, = (other.path.parent / "another.fold.vectors").iterdir()
        self.assertNotEqual(entry.name, other_entry.name)
        other_entry.write_bytes(entry.read_bytes())
        self.assertIsNone(vector_cache.read(other, self.doc, self.model, self.texts))

    async def test_atomic_failure_and_removal_affect_only_requested_item(self):
        self.write()
        with patch("assistant.vector_cache.os.replace", side_effect=OSError("read-only volume")):
            self.write(rows=self.rows[::-1])
        np.testing.assert_allclose(self.read(), self.rows, atol=1e-4)
        self.assertEqual(len(list(self.folder.iterdir())), 1)
        another = uid()
        self.write(doc=another)
        for _ in range(2):
            vector_cache.discard(self.vault, self.doc)
        self.assertIsNone(self.read())
        self.assertIsNotNone(self.read(another))

    async def test_invalid_matrices_and_unwritable_cache_do_not_affect_vault(self):
        for invalid in [self.rows[1:], self.rows[:, :64], self.rows*0,
                        np.full_like(self.rows, np.nan)]:
            self.write(rows=invalid)
            self.assertIsNone(self.read())
        self.folder.rmdir()
        self.folder.write_bytes(b"unavailable")
        self.write()
        self.assertIsNone(self.read())
        vector_cache.discard(self.vault, self.doc)
        self.assertEqual(self.folder.read_bytes(), b"unavailable")
