#!/bin/zsh
set -e
cd -- "$(dirname -- "$0")"
python3 -m unittest discover -v
python3 -m py_compile reconcilia/*.py tests/*.py
if command -v node >/dev/null; then node --check reconcilia/web/app.js; fi
