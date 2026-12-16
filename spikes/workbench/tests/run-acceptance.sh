#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

mkdir -p evidence
: > evidence/unit-tests.log
: > evidence/w04-core-tests.log
: > evidence/w04-cli-tests.log
: > evidence/browser-acceptance.log
rm -f evidence/w04-real-run-1.json evidence/w04-real-run-2.json evidence/w04-fixture-fail.json \
  evidence/w04-partial-should-not-exist.json \
  evidence/w04-timeout-should-not-exist.json evidence/w04-cancel-should-not-exist.json

echo "[1/4] W01-W03 单元测试与静态审计（保留原 36 项）"
node --test tests/unit.test.mjs 2>&1 | tee evidence/unit-tests.log

echo
echo "[2/4] W04 核心/一致性/完整性单测"
node --test tests/w04-core.test.mjs 2>&1 | tee evidence/w04-core-tests.log

echo
echo "[3/4] W04 本地采集 CLI 端到端验收（真实双快照、失败隐私夹具、不完整集合、超时/取消清理、输出隐私）"
node --test tests/w04-cli.test.mjs 2>&1 | tee evidence/w04-cli-tests.log

echo
echo "[4/4] 本地浏览器验收（Playwright + 本机 Chrome，离线隔离配置；含 W04 全链路）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/browser-acceptance.cjs 2>&1 | tee evidence/browser-acceptance.log

echo
echo "全部验收通过。证据目录：$ROOT/evidence"
