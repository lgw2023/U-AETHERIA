#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
for patch in *.patch; do patch -s "$1/${patch%.patch}.swift" < "$patch"; done
cat Work.metal >> "$1/Body.metal"
