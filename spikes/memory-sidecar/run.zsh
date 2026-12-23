#!/bin/zsh
# Use a dedicated scratch folder and a prepared venv. No credentials or network.
set -eu
umask 077
repo=${0:A:h:h:h}
if [[ ! -f "$repo/aetheria_m0/progress_event.py" ]]; then
  print -u2 "Historical benchmark retired. Reproduce in a separate checkout of f7eb464c."
  exit 1
fi
python=${1:a}
model=${2:A}
scratch=$(mktemp -d "${3:?scratch parent required}/side.XXXXXX")
cd "$scratch"
exec env -i HOME="$scratch" TMPDIR="$scratch" MEM0_DIR="$scratch/mem0" \
  MEM0_TELEMETRY=false HF_HUB_OFFLINE=1 PYTHONPATH="$repo" PATH=/usr/bin:/bin \
  /usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network*)' \
  "$python" -B "$repo/spikes/memory-sidecar/compare.py" "$model"
