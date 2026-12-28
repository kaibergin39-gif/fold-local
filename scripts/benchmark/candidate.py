"""Optional benchmark-only installer. Running this script downloads about 2.3 GB."""
import hashlib
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile

CANDIDATE = "mlx-community/Qwen3-4B-Instruct-2507-4bit"
REVISION = "50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b"
TARGET = Path(__file__).resolve().parents[2] / ".tools" / "model-trials" / "qwen-4b"
FILES = {
    "added_tokens.json": (707, "c0284b582e14987fbd3d5a2cb2bd139084371ed9acbae488829a1c900833c680"),
    "chat_template.jinja": (4040, "40c21f34cf67d8c760ef72f8ad3ae5afad514299d4b06e91dd9a8d705af7b541"),
    "config.json": (938, "574349e5a343236546fda55e4744a76e181f534182d7dc60ff1bad7e7a502849"),
    "generation_config.json": (238, "835fffe355c9438e7a25be099b3fccaa98350b83451f9fd2d99512e74f1ade48"),
    "merges.txt": (1671853, "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5"),
    "model.safetensors": (2263022417, "2a73c6c248601ab904e035548abd8e6abb65ea27dcb5f342fb0a8910eb44173f"),
    "model.safetensors.index.json": (63964, "388d811b8b7c2608dd04cce1bcb04a8bf715d19b42790894e6d3427ff429a777"),
    "special_tokens_map.json": (613, "76862e765266b85aa9459767e33cbaf13970f327a0e88d1c65846c2ddd3a1ecd"),
    "tokenizer.json": (11422654, "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4"),
    "tokenizer_config.json": (5440, "4397cc477eb6d79715ccd2000accd6b3531928f30029665832fa1b255f24d2b9"),
    "vocab.json": (2776833, "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910"),
}


def verified(path, name):
    size, digest = FILES[name]
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def install():
    TARGET.mkdir(parents=True, exist_ok=True)
    for name, (size, _) in FILES.items():
        dest = TARGET / name
        if verified(dest, name):
            continue
        with NamedTemporaryFile(dir=TARGET, delete=False) as f:
            temp = Path(f.name)
        try:
            subprocess.run([
                "/usr/bin/curl", "-q", "--proto", "=https", "--proto-redir", "=https",
                "--location", "--fail", "--progress-bar", "--retry", "2",
                "--connect-timeout", "20", "--max-time", "1800", "--max-filesize", str(size),
                "-o", str(temp), f"https://huggingface.co/{CANDIDATE}/resolve/{REVISION}/{name}",
            ], check=True)
            if not verified(temp, name):
                raise SystemExit(f"Verification failed for {name}.")
            temp.replace(dest)
        finally:
            temp.unlink(missing_ok=True)
    print(f"Verified {CANDIDATE}@{REVISION}")


if __name__ == "__main__":
    install()
