#!/bin/sh
# Run a script here with the platform's venv and pfa_tools on the path
# (same as platform/pfa).
set -e
DIR=$(cd "$(dirname "$0")" && pwd)
PLATFORM="$DIR/../../platform"
export PYTHONPATH="$PLATFORM/backend/src${PYTHONPATH:+:$PYTHONPATH}"
script="$1"; shift
exec "$PLATFORM/backend/.venv/bin/python" "$DIR/$script" "$@"
