"""Offline BGE sentence encoding. The model is shared, but no project vectors or text are cached here."""
from functools import lru_cache
import hashlib
from threading import Lock

import numpy as np

from .embedding_weights import MODEL, REPOSITORY, REVISION, TOKENIZER, Weight, installed


DIM = 384
# Update the pipeline version when tokenization, pooling or the query prefix changes.
MODEL_ID = f"{REPOSITORY}@{REVISION}:q8-cls-v1"
_PREFIX = "Represent this sentence for searching relevant passages: "
_SIZE = 512
_OVERLAP = 32
_LOCK = Lock()


class EmbeddingUnavailable(RuntimeError):
    """The caller can continue with keyword retrieval."""


def _read(weight: Weight) -> bytes:
    with weight.path.open("rb") as stream:
        raw = stream.read(weight.size + 1)
    if len(raw) != weight.size or hashlib.sha256(raw).hexdigest() != weight.sha256:
        raise EmbeddingUnavailable("Embedding file verification failed. Run Setup.command again.")
    return raw


@lru_cache(maxsize=1)
def _load():
    # Keep normal chat independent of the model. Never resolve a repository or
    # run a remote tokenizer at inference time. Parse the exact verified bytes.
    from tokenizers import Tokenizer
    import onnxruntime as ort

    ort.disable_telemetry_events()
    tokenizer = Tokenizer.from_buffer(_read(TOKENIZER))
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(_read(MODEL), sess_options=options, providers=["CPUExecutionProvider"])
    return tokenizer, session


def _windows(tokens: list[int], capacity: int):
    """Cover both ends even for dense text, balancing the final two windows."""
    if len(tokens) <= capacity:
        yield tokens
        return
    step = capacity - _OVERLAP
    count = (len(tokens) - _OVERLAP + step - 1) // step
    stride = (len(tokens) - _OVERLAP + count - 1) // count
    for start in range(0, len(tokens) - _OVERLAP, stride):
        yield tokens[start:start + stride + _OVERLAP]


def _normalize(rows: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(rows, axis=1, keepdims=True)
    if not np.all(np.isfinite(norms) & (norms > 0)):
        raise EmbeddingUnavailable("The local encoder returned an invalid embedding.")
    return rows / norms


def _pool(session, sequences: list[list[int]]) -> np.ndarray:
    ids = np.zeros((len(sequences), max(map(len, sequences))), dtype=np.int64)
    mask = np.zeros_like(ids)
    for i, sequence in enumerate(sequences):
        ids[i, :len(sequence)] = sequence
        mask[i, :len(sequence)] = 1
    # Limit concurrent CPU and native memory usage. No batching across callers.
    with _LOCK:
        hidden, = session.run(["last_hidden_state"], {
            "input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids),
        })
    # BAAI BGE v1.5 uses the first token of the final hidden state.
    return _normalize(hidden[:, 0, :])


def encode(texts: list[str], *, query: bool = False) -> np.ndarray:
    """Return one normalized 384-dimensional float32 vector per input, in order.

    Call from the app's worker thread. Input windows share neither tokens nor
    state across calls. Only queries receive the BGE retrieval instruction.
    """
    if not texts:
        return np.empty((0, DIM), dtype=np.float32)
    try:
        with _LOCK:
            tokenizer, session = _load()
        prefix = tokenizer.encode(_PREFIX, add_special_tokens=False).ids if query else []
        capacity = _SIZE - len(prefix) - 2
        vectors = np.zeros((len(texts), DIM), dtype=np.float32)
        rows, sequences = [], []

        def flush():
            embeddings = _pool(session, sequences)
            for row, vector in zip(rows, embeddings):
                vectors[row] += vector
            sequences.clear()
            rows.clear()

        for i, text in enumerate(texts):
            tokens = tokenizer.encode(text, add_special_tokens=False).ids
            for window in _windows(tokens, capacity):
                # Pinned BERT tokenizer uses [CLS]=101, [SEP]=102, [PAD]=0.
                sequence = [101, *prefix, *window, 102]
                # Avoid padding several short memory notes to full document length.
                if sequences and abs(len(sequences[0]) - len(sequence)) > 48:
                    flush()
                sequences.append(sequence)
                rows.append(i)
                if query or len(rows) == 4:
                    flush()
        if rows:
            flush()
        return _normalize(vectors)
    except EmbeddingUnavailable:
        raise
    except Exception:
        # Never include paths, raw text, tokenizer diagnostics or vectors.
        raise EmbeddingUnavailable("Local embedding unavailable. Run Setup.command again.") from None
