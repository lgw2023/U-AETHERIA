#!/bin/sh
set -eu

python3 -B spikes/avatar/art-preview/verify-review-index.py \
  --output "$CHECK_OUTPUT/avatar-art-review-index.json"
python3 -B spikes/avatar/art-preview/tests/test_verify_review_index.py
python3 -B spikes/avatar/art-preview/export-studio-reference.py --check

cd spikes/avatar/art-preview
npm ci --ignore-scripts --no-audit --no-fund
npm test
npx --no-install playwright install chromium
AVATAR_PREVIEW_ARTIFACTS="$CHECK_OUTPUT/avatar-art-preview" npm run test:browser
