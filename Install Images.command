#!/bin/zsh
set -eu
cd -- "${0:A:h}"
if [[ ! -x .venv/bin/python ]]; then
    echo "Run Setup.command first to install Fold." >&2
    exit 1
fi

cat <<'NOTICE'
Optional image generation for Fold

This installer downloads about 9 GB from Hugging Face to your Mac.
Fold uses VisualInference's 6-bit MLX conversion of FLUX.3 Image Klein.
https://huggingface.co/VisualInference/FLUX-3-Image-Klein-MLX-6bit

Downloading the model means accepting the FLUX Kommunity License v.1.0
from Black Forest Labs. Review the terms, including restrictions on
commercial use, before continuing.
https://huggingface.co/black-forest-labs/flux-3-image-klein/blob/main/LICENSE.md

NOTICE
printf 'Type yes to accept the license and download the model, or press Return to cancel. '
if ! read -r answer || [[ "$answer" != yes ]]; then
    echo "Canceled. No files downloaded."
    exit 0
fi

echo "Downloading and verifying the image weights…"
export HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_OFFLINE=0
.venv/bin/python -c 'from assistant.image_weights import snapshot; print(snapshot(download=True))'
echo "Image model verified. Open Fold to use it offline."
