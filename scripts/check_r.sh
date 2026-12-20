#!/bin/sh
# No GPU, signing material, external artwork or desktop session required.
set -eu
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$PWD:$PWD/m0/tests"
python3 scripts/validate_protocol_contracts.py
python3 -m unittest m0.tests.test_avatar_signal m0.tests.test_desktop_heartbeat m0.tests.test_dev_metal
python3 -m unittest discover -s spikes/avatar-studio/adapters/metal -p 'test_profile_frames.py'
python3 spikes/avatar/art-preview/verify-review-index.py
node --test spikes/avatar-studio/tests/*.test.mjs
python3 scripts/checks/metal_guard.py
