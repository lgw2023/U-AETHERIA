#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
./run build-lab.py
node probe.mjs >logs/probe.json
node plan.mjs "${1:-133}"
./run build-lab.py
node clock-test.mjs
node trial-check.mjs >logs/probe-trial.log
