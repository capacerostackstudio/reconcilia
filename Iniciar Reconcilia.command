#!/bin/zsh
set -e
cd -- "$(dirname -- "$0")"
exec python3 -m reconcilia.app --port 8765 --mapping examples/mapping.json
