#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
root=$(mktemp -d "${TMPDIR:-/tmp}/byok.XXXXXXXX")
xcrun clang++ -std=c++20 -Wall -Werror -Wno-unused-function -fobjc-arc -DPET_INSTRUMENTATION -framework Cocoa -framework Metal \
  -framework Security KeychainSmoke.mm -o "$root/probe"
trap '"$root/probe" "$root" clear >/dev/null 2>&1 || true' EXIT
for step in save read clear missing; do
  code=0
  "$root/probe" "$root" "$step" >> "$root/output" 2>&1 || code=$?
  if grep -Eq 'sk-[A-Za-z0-9_-]{16,}' "$root/output"; then echo 'credential leak' >&2; exit 1; fi
  echo "$step exit=$code"
  test "$code" = 0
done
