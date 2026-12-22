#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
out=${1:?absolute path}
[[ "$out" = /* && ! -e "$out" ]] || exit 2
bash ../h7c/build.sh "$out"
THEATRE="$PWD/overlay.sh" bash ../h8b/compile.sh "$out" "$PWD/Work.swift"
