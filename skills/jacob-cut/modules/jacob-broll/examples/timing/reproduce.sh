#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
R=$(python3 scripts/run.py run examples/timing/input/shot.json "$2" --font "$1" | python3 -c 'import json,sys; print(json.load(sys.stdin)["run"])')
python3 scripts/run.py verify "$2" "$R"
python3 examples/timing/compare.py "$2/runs/$R"
