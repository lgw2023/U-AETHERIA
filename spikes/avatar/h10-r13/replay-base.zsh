#!/bin/zsh
set -eu
cd "${0:A:h}"
source stage.zsh
for name in portrait spread knock tempo turn reading chapter pair;do
 if [[ $(awk -v key="base-$name" '$2==key{result=$3} END{print result}' logs/checks.txt) != 0 ]];then
  mkdir -p logs/pilot/first-$name
  cp logs/base-$name.log logs/baseline-$name-playback*.json logs/pilot/first-$name/
  h09_validate_stage base-$name ./run baseline-view.py $name
 fi
done
exit "$failed"
