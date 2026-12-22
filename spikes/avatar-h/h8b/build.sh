#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
out=${1:?private build directory}
[[ "$out" = /* && ! -e "$out" ]] || exit 2
bash ../h7c/build.sh "$out"
bash compile.sh "$out"
