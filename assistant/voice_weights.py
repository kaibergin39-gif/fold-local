"""Public multilingual Whisper weights. Only the explicit installer may download."""

import hashlib
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
from typing import NamedTuple


BASE = Path(__file__).resolve().parents[1] / ".tools" / "voice"
PYTHON = BASE / "env/bin/python"


class Weight(NamedTuple):
    path: Path
    revision: str
    size: int
    sha256: str

    @property
    def url(self):
        return f"https://huggingface.co/{self.revision}/{self.path.name}"


MODEL = Weight(BASE / "ggml-small-q5_1.bin",
               "ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1",
               190_085_487, "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb")
VAD = Weight(BASE / "ggml-silero-v6.2.0.bin",
             "ggml-org/whisper-vad/resolve/9ffd54a1e1ee413ddf265af9913beaf518d1639b",
             885_098, "2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987")
WEIGHTS = (MODEL, VAD)


def installed() -> bool:
    try:
        return PYTHON.is_file() and all(w.path.is_file() and w.path.stat().st_size == w.size for w in WEIGHTS)
    except OSError:
        return False


def verified(path: Path, weight: Weight = MODEL) -> bool:
    if not path.is_file() or path.stat().st_size != weight.size:
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == weight.sha256


def install(weight: Weight):
    if verified(weight.path, weight):
        return
    BASE.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=BASE, delete=False) as temp:
        path = Path(temp.name)
    try:
        subprocess.run(["/usr/bin/curl", "--proto", "=https", "--proto-redir", "=https",
                        "--location", "--fail", "--progress-bar", "--retry", "2",
                        "-o", str(path), weight.url], check=True)
        if not verified(path, weight):
            raise SystemExit("The downloaded voice model did not match its checksum. Please retry.")
        path.replace(weight.path)
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    for item in WEIGHTS:
        install(item)
