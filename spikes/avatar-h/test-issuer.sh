#!/bin/bash
# Private acceptance only. Never reads an issuer key or changes the original files.
set -euo pipefail
umask 077
bin=$1
pub=$2
pin=$3
file=$4
tmp=$(mktemp -d "${TMPDIR:?}/h01.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
cp "$file" "$tmp/test.avatar"
cp "$file.sig" "$tmp/test.avatar.sig"
verify() { "$bin" verify h01 "$pub" "$1" "$tmp/test.avatar"; }
reject() { if verify "$1"; then echo "unexpected acceptance" >&2; exit 1; fi; }
verify "$pin"
reject "0$pin"
printf x >> "$tmp/test.avatar"
reject "$pin"
cp "$file" "$tmp/test.avatar"
printf x > "$tmp/test.avatar.sig"
reject "$pin"
rm "$tmp/test.avatar.sig"
reject "$pin"
ln -s "$file.sig" "$tmp/test.avatar.sig"
reject "$pin"
echo 'PASS pin, payload, signature, missing and linked sidecar'
