#!/bin/sh
set -eu
cd "$(dirname "$0")"
if command -v uv >/dev/null 2>&1; then
    uv venv --allow-existing --python 3.11 .venv
    uv pip sync --python .venv/bin/python --require-hashes requirements.lock
else
    python3.11 -m venv .venv
    .venv/bin/python -m pip install --disable-pip-version-check --require-hashes -r requirements.lock
fi
.venv/bin/python -c 'import sys,httpx,regex,scipy; assert sys.version_info[:2]==(3,11)'
