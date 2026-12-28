"""Install the pinned public BGE files. Only this explicit setup step uses the network."""
import hashlib
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import NamedTuple


BASE = Path(__file__).resolve().parents[1] / ".tools" / "embeddings"
REPOSITORY = "Xenova/bge-small-en-v1.5"
REVISION = "ea104dacec62c0de699686887e3f920caeb4f3e3"


class Weight(NamedTuple):
    filename: str
    size: int
    sha256: str

    @property
    def path(self) -> Path:
        return BASE / Path(self.filename).name

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{self.filename}"


MODEL = Weight("onnx/model_quantized.onnx", 34_014_426,
               "6c9c6101a956d62dfb5e7190c538226c0c5bb9cb27b651234b6df063ee7dbfe4")
TOKENIZER = Weight("tokenizer.json", 711_396,
                   "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66")
WEIGHTS = (MODEL, TOKENIZER)


def installed() -> bool:
    """Quick file presence check. The encoder separately verifies bytes on first use."""
    try:
        return all(w.path.is_file() and w.path.stat().st_size == w.size for w in WEIGHTS)
    except OSError:
        return False


def verified(path: Path, weight: Weight) -> bool:
    if not path.is_file() or path.stat().st_size != weight.size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == weight.sha256


def install(weight: Weight):
    if verified(weight.path, weight):
        return
    BASE.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=BASE, delete=False) as temp:
        path = Path(temp.name)
    try:
        subprocess.run(["/usr/bin/curl", "-q", "--proto", "=https", "--proto-redir", "=https",
                        "--location", "--fail", "--progress-bar", "--retry", "2",
                        "--max-filesize", str(weight.size), "--connect-timeout", "20", "--max-time", "600",
                        "-o", str(path), weight.url], check=True)
        if not verified(path, weight):
            raise SystemExit("The embedding model download did not match its checksum. Please retry.")
        path.replace(weight.path)
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    for item in WEIGHTS:
        install(item)
    print("BGE Small is ready for local semantic search.")
