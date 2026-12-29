#!/bin/zsh
set -eu
cd -- "${0:A:h}"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

if ! command -v npm >/dev/null; then
    echo "Install Node.js with npm, then run Setup.command again." >&2
    exit 1
fi

echo "Installing Fold's Python and browser dependencies…"
if [[ ! -x .tools/bin/uv ]]; then
    python3 -m pip install --disable-pip-version-check --target .tools uv==0.14.0
fi
.tools/bin/uv sync --frozen --python 3.12
PLAYWRIGHT_BROWSERS_PATH="$PWD/.tools/browsers" .venv/bin/python -m playwright install --only-shell chromium
(
    cd web
    npm ci --no-audit --no-fund
    npm run build
)

echo "Installing the local BGE search model (35 MB)…"
.venv/bin/python -B -m assistant.embedding_weights

echo "Checking Neutrino-2. The first download is about 5 GB."
export HF_HUB_DISABLE_TELEMETRY=1 FERMION_NO_UPDATE_CHECK=1 COLLIDER_NO_PREFIX_CACHE=1
.venv/bin/fermion doctor
.venv/bin/fermion generate neutrino-2 'Reply only with Ready.' --effort none --max-new 32
echo "Setup finished. Double-click Start Fold.command to open Fold."
