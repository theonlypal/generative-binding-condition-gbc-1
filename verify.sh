#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then ./setup.sh; fi
.venv/bin/python -m unittest discover -s tests
exec .venv/bin/python -m gbc.cli verify "$@"
