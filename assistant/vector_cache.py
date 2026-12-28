"""Rebuildable per-document vectors. Only ciphertext leaves memory.

The caller selects the document from the unlocked vault and rechecks the
session after any asynchronous embedding work. These operations never await.
"""
import hashlib
import os
import secrets
import stat
from contextlib import contextmanager

import numpy as np
from cryptography.exceptions import InvalidTag

from .vault import Vault

_FORMAT = b"Fold/project-vectors/v1/384/f16-le\0"
_DIM = 384
_MAX_ROWS = 4096
_STORAGE = np.dtype("<f2")
_NONCE = 12
_TAG = 16


@contextmanager
def _entry(vault: Vault, doc_id: str, *, create=False):
    if vault.cipher is None or not vault.header:
        raise ValueError("Vault locked")
    # Opaque names use the random document ID. No filenames or content hashes
    # are stored. Operations stay relative to this private directory descriptor.
    name = hashlib.sha256(vault.header + doc_id.encode()).hexdigest() + ".fvec"
    folder = vault.path.with_name(vault.path.name + ".vectors")
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield directory, name
    finally:
        os.close(directory)


def _context(vault: Vault, doc_id: str, model: str, passages: list[str]) -> bytes:
    # Bind the encrypted matrix to the model and exact ordered encoder input.
    # Lengths distinguish different chunk boundaries even for identical text.
    digest = hashlib.sha256()
    for field in (doc_id, model, *passages):
        raw = field.encode()
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return _FORMAT + vault.header + digest.digest()


def read(vault: Vault, doc_id: str, model: str, passages: list[str]) -> np.ndarray | None:
    """Return one normalized float32 row per passage. Any miss requires rebuilding."""
    count = len(passages)
    if not 0 < count <= _MAX_ROWS:
        return None
    size = _NONCE + count * _DIM * _STORAGE.itemsize + _TAG
    try:
        with _entry(vault, doc_id) as (directory, name):
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size != size:
                    return None
                protected = stream.read(size + 1)
        if len(protected) != size:
            return None
        aad = _context(vault, doc_id, model, passages)
        raw = vault.cipher.decrypt(protected[:_NONCE], protected[_NONCE:], aad)
        rows = np.frombuffer(raw, dtype=_STORAGE).reshape(count, _DIM).astype(np.float32)
        norms = np.linalg.norm(rows, axis=1, keepdims=True)
        if not np.all(np.abs(norms - 1) < 0.002):
            return None
        return rows / norms
    except (OSError, InvalidTag, ValueError):
        return None


def write(vault: Vault, doc_id: str, model: str, passages: list[str], vectors: np.ndarray) -> None:
    """Atomically publish a complete encrypted matrix. The archive is independent."""
    if not 0 < len(passages) <= _MAX_ROWS or vectors.shape != (len(passages), _DIM):
        return
    try:
        with _entry(vault, doc_id, create=True) as (directory, name):
            if not np.all(np.abs(np.linalg.norm(vectors, axis=1) - 1) < 0.001):
                return
            nonce = secrets.token_bytes(_NONCE)
            aad = _context(vault, doc_id, model, passages)
            protected = nonce + vault.cipher.encrypt(nonce, vectors.astype(_STORAGE).tobytes(), aad)
            tmp = secrets.token_hex(16) + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(protected)
                os.replace(tmp, name, src_dir_fd=directory, dst_dir_fd=directory)
            except BaseException:
                os.unlink(tmp, dir_fd=directory)
                raise
    except (OSError, ValueError):
        pass


def discard(vault: Vault, doc_id: str) -> None:
    """Remove a cached document after its archive mutation commits."""
    try:
        with _entry(vault, doc_id) as (directory, name):
            os.unlink(name, dir_fd=directory)
    except (OSError, ValueError):
        pass
