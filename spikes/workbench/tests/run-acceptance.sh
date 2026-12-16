#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

mkdir -p evidence
: > evidence/unit-tests.log
: > evidence/browser-acceptance.log

echo "[1/2] 单元测试与静态审计"
node --test tests/unit.test.mjs 2>&1 | tee evidence/unit-tests.log

echo
echo "[2/2] 本地浏览器验收（Playwright + 本机 Chrome，离线隔离配置）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/browser-acceptance.cjs 2>&1 | tee evidence/browser-acceptance.log

echo
echo "全部验收通过。证据目录：$ROOT/evidence"
