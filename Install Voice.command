#!/bin/zsh
set -eu
cd -- "${0:A:h}"
if [[ ! -x .venv/bin/python || ! -x .tools/bin/uv ]]; then
    echo "Run Setup.command first to install Fold." >&2
    exit 1
fi

echo "Installing local speech recognition for Fold (about 200 MB)…"
base=.tools/voice
mkdir -p "$base"
if [[ ! -x "$base/env/bin/python" ]]; then
    .tools/bin/uv venv --python "$PWD/.venv/bin/python" "$base/env"
fi
.tools/bin/uv pip install --only-binary=:all: --python "$base/env/bin/python" -r scripts/voice-requirements.txt
"$base/env/bin/python" -I -c 'from pywhispercpp.model import Model'
.venv/bin/python -B -m assistant.voice_weights
echo "Whisper small is ready. Open Voice in Fold to use it offline."
