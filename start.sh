#!/usr/bin/env bash
# English Partner - macOS/Linux launcher. Then open the printed URL in your browser.
set -e
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
[ -x .venv/bin/python ] || $PY -m venv .venv
. .venv/bin/activate
# (Re)install when requirements.txt changed since the last install.
if ! cmp -s requirements.txt .venv/.deps-ok; then
  python -m pip install --upgrade pip >/dev/null
  python -m pip install -r requirements.txt
  cp requirements.txt .venv/.deps-ok
fi
exec python -m server
