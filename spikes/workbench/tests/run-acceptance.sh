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
: > evidence/w06-core-tests.log
: > evidence/w06-cli-tests.log
: > evidence/w06-browser-acceptance.log
: > evidence/w07-core-tests.log
: > evidence/w07-collect.log
: > evidence/w07-cli-tests.log
: > evidence/w07-browser-acceptance.log
rm -f evidence/w04-real-run-1.json evidence/w04-real-run-2.json evidence/w04-fixture-fail.json \
  evidence/w04-partial-should-not-exist.json \
  evidence/w04-timeout-should-not-exist.json evidence/w04-cancel-should-not-exist.json
rm -f evidence/desktop-w05-monitor.png evidence/narrow-w05-monitor.png \
  evidence/desktop-w05-workbench.png evidence/narrow-w05-workbench.png \
  evidence/w05-browser-report.json \
  evidence/desktop-w06-debug.png evidence/narrow-w06-debug.png evidence/desktop-w06-compare-report.png \
  evidence/w06-browser-report.json \
  evidence/w06-sample-single.md evidence/w06-sample-single.json \
  evidence/w06-sample-compare.md evidence/w06-sample-compare.json \
  evidence/w07-real-round-1.json evidence/w07-real-round-2.json \
  evidence/w07-comparison-report.md evidence/w07-comparison-report.json \
  evidence/desktop-w07-overview.png evidence/desktop-w07-compare.png evidence/narrow-w07-overview.png \
  evidence/w07-browser-report.json

echo "[1/14] W01-W03 单元测试与静态审计（保留原 36 项）"
node --test tests/unit.test.mjs 2>&1 | tee evidence/unit-tests.log

echo
echo "[2/14] W04 核心/一致性/完整性单测"
node --test tests/w04-core.test.mjs 2>&1 | tee evidence/w04-core-tests.log

echo
echo "[3/14] W04 本地采集 CLI 端到端验收（真实双快照、失败隐私夹具、不完整集合、超时/取消清理、输出隐私）"
node --test tests/w04-cli.test.mjs 2>&1 | tee evidence/w04-cli-tests.log

echo
echo "[4/14] W01-W04 本地浏览器验收（Playwright + 本机 Chrome，离线隔离配置；保留原 48 项）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/browser-acceptance.cjs 2>&1 | tee evidence/browser-acceptance.log

echo
echo "[5/14] W05 核心/异常边界/96 点下采样/快照校验/W03 可比性/窗口关闭与失败清理单测"
node --test tests/w05-core.test.mjs 2>&1 | tee evidence/w05-core-tests.log

echo
echo "[6/14] W05 实时监控 CLI 端到端（真实 headless 采样、异常、导出/W02/W03、暂停恢复停止、信号清理与隐私）"
node --test tests/w05-cli.test.mjs 2>&1 | tee evidence/w05-cli-tests.log

echo
echo "[7/14] W05 隔离浏览器验收（离线 monitor.html、受控帧、键盘/窄屏、真实快照导入诊断与对比、零外部请求）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w05-browser-acceptance.cjs 2>&1 | tee evidence/w05-browser-acceptance.log

echo
echo "[8/14] W06 可视化调试与脱敏诊断报告核心单测（中性峰值/阈值状态/可复查评估/时间线/筛选/隐私白名单/下采样/不完整/日志截断/W03 对比/规则阈值）"
node --test tests/w06-core.test.mjs 2>&1 | tee evidence/w06-core-tests.log

echo
echo "[9/14] W06 CLI 安全与受控验收（真实 evidence 边界/符号链接越界/正式长测命名保护/普通文件与大小上限/脱敏错误/原子输出）"
node --test tests/w06-cli.test.mjs 2>&1 | tee evidence/w06-cli-tests.log

echo
echo "[10/14] W06 隔离浏览器验收（入口/时间线交互/W02 联动/隐私哨兵/单份与对比报告下载/窄屏/零外部请求）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w06-browser-acceptance.cjs 2>&1 | tee evidence/w06-browser-acceptance.log

echo
echo "[11/14] W07 统一可观测性核心/协议/覆盖缺口/跨线对齐/对比报告/隐私与静态审计单测"
node --test tests/w07-core.test.mjs 2>&1 | tee evidence/w07-core-tests.log

echo
echo "[12/14] W07 真实跨线采集两轮（A/R/H/iOS 已有/W 侧只读检查 + V/T/D/W 缺口；无网络、无覆盖）"
node tools/w07-collect.mjs --profile all --out evidence/w07-real-round-1.json 2>&1 | tee evidence/w07-collect.log
node tools/w07-collect.mjs --profile all --out evidence/w07-real-round-2.json 2>&1 | tee -a evidence/w07-collect.log

echo
echo "[13/14] W07 CLI 安全/受控状态（失败/超时/取消/资源缺失/脱敏/输出边界/符号链接与命名保护/H 只读核验）"
node --test tests/w07-cli.test.mjs 2>&1 | tee evidence/w07-cli-tests.log

echo
echo "[14/14] W07 隔离浏览器验收（入口/覆盖缺口/真实与合成导入/筛选到任务日志/W01/W02/W03/W06/脱敏报告下载/窄屏键盘/零外部请求）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w07-browser-acceptance.cjs 2>&1 | tee evidence/w07-browser-acceptance.log

echo
echo "全部验收通过。证据目录：$ROOT/evidence"
