#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

mkdir -p evidence
: > evidence/unit-tests.log
: > evidence/w04-core-tests.log
: > evidence/w04-cli-tests.log
: > evidence/browser-acceptance.log
: > evidence/w05-core-tests.log
: > evidence/w05-cli-tests.log
: > evidence/w05-browser-acceptance.log
rm -f evidence/w04-real-run-1.json evidence/w04-real-run-2.json evidence/w04-fixture-fail.json \
  evidence/w04-partial-should-not-exist.json \
  evidence/w04-timeout-should-not-exist.json evidence/w04-cancel-should-not-exist.json
rm -f evidence/desktop-w05-monitor.png evidence/narrow-w05-monitor.png \
  evidence/desktop-w05-workbench.png evidence/narrow-w05-workbench.png \
  evidence/w05-browser-report.json

echo "[1/7] W01-W03 单元测试与静态审计（保留原 36 项）"
node --test tests/unit.test.mjs 2>&1 | tee evidence/unit-tests.log

echo
echo "[2/7] W04 核心/一致性/完整性单测"
node --test tests/w04-core.test.mjs 2>&1 | tee evidence/w04-core-tests.log

echo
echo "[3/7] W04 本地采集 CLI 端到端验收（真实双快照、失败隐私夹具、不完整集合、超时/取消清理、输出隐私）"
node --test tests/w04-cli.test.mjs 2>&1 | tee evidence/w04-cli-tests.log

echo
echo "[4/7] W01-W04 本地浏览器验收（Playwright + 本机 Chrome，离线隔离配置；保留原 48 项）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/browser-acceptance.cjs 2>&1 | tee evidence/browser-acceptance.log

echo
echo "[5/7] W05 核心/异常边界/96 点下采样/快照校验/W03 可比性/窗口关闭与失败清理单测"
node --test tests/w05-core.test.mjs 2>&1 | tee evidence/w05-core-tests.log

echo
echo "[6/7] W05 实时监控 CLI 端到端（真实 headless 采样、异常、导出/W02/W03、暂停恢复停止、信号清理与隐私）"
node --test tests/w05-cli.test.mjs 2>&1 | tee evidence/w05-cli-tests.log

echo
echo "[7/7] W05 隔离浏览器验收（离线 monitor.html、受控帧、键盘/窄屏、真实快照导入诊断与对比、零外部请求）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w05-browser-acceptance.cjs 2>&1 | tee evidence/w05-browser-acceptance.log

echo
echo "全部验收通过。证据目录：$ROOT/evidence"
