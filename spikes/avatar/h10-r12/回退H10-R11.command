#!/bin/zsh
set -eu
cd "${0:A:h}"
exec ./run rollback.py "$@"
