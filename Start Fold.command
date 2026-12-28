#!/bin/zsh
set -eu
cd -- "${0:A:h}"
if [[ ! -x .venv/bin/python || ! -f web/dist/index.html ]]; then
    echo "Run Setup.command first to install Fold." >&2
    exit 1
fi
exec .venv/bin/python scripts/launcher.py start "$@"
