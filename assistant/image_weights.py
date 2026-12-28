"""Pinned snapshot shared by the explicit installer and offline image worker."""

import hashlib
from pathlib import Path

REPO = "VisualInference/FLUX-3-Image-Klein-MLX-6bit"
REVISION = "ff3aacda6ceb95207e8dbafcf7b1e4fcd94e9a5c"
WEIGHTS = {
    "text_encoder/model.safetensors": (3845166228, "5dea352635b0d1f76901dd1977c3d4ac99bda6526053137cb4f2a881df93865c"),
    "transformer/model.safetensors": (4832940085, "c19b0f2f25de0dd97e1456562943deee1e9f81c01d13855a18b6afb1ddca9173"),
    "vae/ae.safetensors": (336211292, "868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3"),
}
SUPPORT = ("config.json", "transformer/config.json", "text_encoder/config.json", "text_encoder/tokenizer.json",
           "text_encoder/tokenizer_config.json", "text_encoder/chat_template.json",
           "text_encoder/vocab.json", "text_encoder/merges.txt", "LICENSE.md", "NOTICE.md", "text_encoder/LICENSE")


def snapshot(*, download=False) -> Path:
    from huggingface_hub import snapshot_download
    path = Path(snapshot_download(
        REPO, revision=REVISION, allow_patterns=[*SUPPORT, *WEIGHTS],
        local_files_only=not download, max_workers=2, token=False,
    ))
    if not all((path / name).is_file() for name in SUPPORT):
        raise FileNotFoundError("Incomplete FLUX.3 snapshot.")
    for name, (size, sha) in WEIGHTS.items():
        file = path / name
        if file.stat().st_size != size:
            raise ValueError(f"Incorrect size for {name}")
        if download:
            with file.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
                    raise ValueError(f"Verification failed for {name}")
            print(f"Verified {name}", flush=True)
    return path
