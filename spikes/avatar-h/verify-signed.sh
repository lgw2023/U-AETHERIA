#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
out=$(mktemp -d "${1:?existing private parent outside the repository}/signed.XXXXXXXX")
bash build.sh "$out" --signed
exe="$out/HPreview"
"$exe" --fixture "$out/project"
args=(--avatar "$out/test.avatar" --public-key "$out/pin")
"$exe" --compile "$out/project" "${args[@]}"
"$exe" "${args[@]}" --test --master "$out/project/master.png" --output "$out/frames"
ln -s "$out/test.avatar" "$out/link.avatar"
cp "$out/test.avatar.sig" "$out/link.avatar.sig"
if "$exe" --avatar "$out/link.avatar" --public-key "$out/pin" --seconds 1; then
    echo "symlink accepted" >&2
    exit 1
fi
echo "PASS signed sandbox $out"
