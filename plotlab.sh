#!/usr/bin/env bash
# Start PlotLab (macOS and Linux): ./plotlab.sh [data file or session.plotlab.json]
# Uses the virtual environment .venv next to this script; see README "Quick start".
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -x "$here/.venv/bin/python" ]; then
    echo "PlotLab: no .venv in $here. Install it first (README, Quick start)." >&2
    exit 1
fi
# shellcheck disable=SC1091
source "$here/.venv/bin/activate"
exec python -m plotlab "$@"
