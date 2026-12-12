#!/usr/bin/env bash
# Parse new/changed PDFs in instructions/ and rebuild the website in dist/.
# Extra arguments go to src/build.py (e.g. --force, --site-only, 75104).
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
exec .venv/bin/python src/build.py "$@"
