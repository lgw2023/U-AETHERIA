#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
for folder in open-alpha alpha;do
 for rev in 06 07 07 06 07 06 06 07;do
  echo "$folder R$rev"
  ./run dispatch.py "$PWD/tmp/cold$rev" "$PWD/review/$folder" --first
 done
done
