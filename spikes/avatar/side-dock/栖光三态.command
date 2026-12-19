#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# Keep private images outside the checkout. On external drives, look in
# the volume's download folder. An explicit path always takes precedence.
if [[ -z ${PERCH_ART_DIR:-} && $here == /Volumes/*/* ]]; then
    volume=${here#/Volumes/}
    export PERCH_ART_DIR="/Volumes/${volume%%/*}/下载"
fi
exec "$here/launch.sh" "$@"
