#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# Share pose and expression discovery with the terminal launcher.
exec "$here/launch.sh" "$@"
