#!/bin/zsh
set -eu
cd -- "${0:A:h}"
if [[ ! -x .venv/bin/python ]]; then
    echo "Fold is not installed."
    exit 0
fi
exec .venv/bin/python scripts/launcher.py stop
