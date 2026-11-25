#!/bin/sh
set -eu

python3 -B spikes/avatar/public_guard.py
PYTHONPATH=spikes/avatar python3 -B -m unittest discover -s spikes/avatar/tests -v
node --test spikes/avatar/tests/*.test.cjs
c++ -std=c++17 -Wall -Wextra -pedantic spikes/avatar/tests/window_geometry.cpp -o "$CHECK_OUTPUT/window-test"
"$CHECK_OUTPUT/window-test"
node --check spikes/avatar/web/pet.js
