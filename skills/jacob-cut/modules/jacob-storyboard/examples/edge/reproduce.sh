#!/bin/sh
set -eu
exec python3 "$(dirname "$0")/compare.py" "$1" --run
