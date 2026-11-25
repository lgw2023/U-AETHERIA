#!/bin/sh
set -eu

cd spikes/avatar/art-preview
npm ci --ignore-scripts --no-audit --no-fund
npm test
npx --no-install playwright install chromium
AVATAR_PREVIEW_ARTIFACTS="$CHECK_OUTPUT/avatar-art-preview" npm run test:browser
