#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

mkdir -p evidence
: > evidence/w11-core-tests.log
: > evidence/w11-cli-tests.log
: > evidence/w11-browser-acceptance.log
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
: > evidence/w08-core-tests.log
: > evidence/w08-cli-tests.log
: > evidence/w08-browser-acceptance.log
: > evidence/w09-core-tests.log
: > evidence/w09-cli-tests.log
: > evidence/w09-real-patrol.log
: > evidence/w09-browser-acceptance.log
: > evidence/w10-core-tests.log
: > evidence/w10-cli-tests.log
: > evidence/w10-browser-acceptance.log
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
  evidence/w07-browser-report.json \
  evidence/w08-real-receipt-3.json evidence/w08-real-archive-3rounds.json \
  evidence/w08-quality-history.redacted.json evidence/w08-quality-report.redacted.md evidence/w08-quality-report.redacted.json \
  evidence/desktop-w08-overview.png evidence/desktop-w08-demo.png evidence/narrow-w08-overview.png \
  evidence/w08-browser-report.json \
  evidence/desktop-w09-demo.png evidence/desktop-w09-patrol.png evidence/narrow-w09-patrol.png \
  evidence/w09-browser-report.json \
  evidence/w09-daily-2026-12-19.redacted.md evidence/w09-daily-2026-12-19.redacted.json \
  evidence/w09-patrol-state.redacted.json \
  evidence/desktop-w10-gate.png evidence/narrow-w10-gate.png \
  evidence/w10-browser-report.json \
  evidence/w10-gate-report.redacted.json evidence/w10-gate-report.redacted.md
rm -f evidence/w11-real-receipt.redacted.json evidence/w11-real-receipt.redacted.md \
  evidence/w11-real-archive.redacted.json evidence/w11-real-checklist.json evidence/w11-real-checklist.md \
  evidence/w11-real-events.jsonl evidence/w11-real-synthetic-receipt.redacted.json \
  evidence/w11-real-synthetic-receipt.redacted.md evidence/w11-real-synthetic-summary.json \
  evidence/desktop-w11-pipeline.png evidence/narrow-w11-pipeline.png evidence/w11-browser-report.json \
  evidence/w11-browser-failure.png \
  evidence/w11-receipt.redacted.json evidence/w11-receipt.redacted.md \
  evidence/w11-delivery-checklist.json evidence/w11-delivery-checklist.md \
  evidence/w11-comparison.redacted.json evidence/w11-comparison.redacted.md
rm -f evidence/w08-real-report-3rounds/w08-quality-report.redacted.md evidence/w08-real-report-3rounds/w08-quality-report.redacted.json
rmdir evidence/w08-real-report-3rounds 2>/dev/null || true

echo "[1/26] W01-W03 单元测试与静态审计（保留原 36 项）"
node --test tests/unit.test.mjs 2>&1 | tee evidence/unit-tests.log

echo
echo "[2/26] W04 核心/一致性/完整性单测"
node --test tests/w04-core.test.mjs 2>&1 | tee evidence/w04-core-tests.log

echo
echo "[3/26] W04 本地采集 CLI 端到端验收（真实双快照、失败隐私夹具、不完整集合、超时/取消清理、输出隐私）"
node --test tests/w04-cli.test.mjs 2>&1 | tee evidence/w04-cli-tests.log

echo
echo "[4/26] W01-W04 本地浏览器验收（Playwright + 本机 Chrome，离线隔离配置；保留原 48 项）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/browser-acceptance.cjs 2>&1 | tee evidence/browser-acceptance.log

echo
echo "[5/26] W05 核心/异常边界/96 点下采样/快照校验/W03 可比性/窗口关闭与失败清理单测"
node --test tests/w05-core.test.mjs 2>&1 | tee evidence/w05-core-tests.log

echo
echo "[6/26] W05 实时监控 CLI 端到端（真实 headless 采样、异常、导出/W02/W03、暂停恢复停止、信号清理与隐私）"
node --test tests/w05-cli.test.mjs 2>&1 | tee evidence/w05-cli-tests.log

echo
echo "[7/26] W05 隔离浏览器验收（离线 monitor.html、受控帧、键盘/窄屏、真实快照导入诊断与对比、零外部请求）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w05-browser-acceptance.cjs 2>&1 | tee evidence/w05-browser-acceptance.log

echo
echo "[8/26] W06 可视化调试与脱敏诊断报告核心单测（中性峰值/阈值状态/可复查评估/时间线/筛选/隐私白名单/下采样/不完整/日志截断/W03 对比/规则阈值）"
node --test tests/w06-core.test.mjs 2>&1 | tee evidence/w06-core-tests.log

echo
echo "[9/26] W06 CLI 安全与受控验收（真实 evidence 边界/符号链接越界/正式长测命名保护/普通文件与大小上限/脱敏错误/原子输出）"
node --test tests/w06-cli.test.mjs 2>&1 | tee evidence/w06-cli-tests.log

echo
echo "[10/26] W06 隔离浏览器验收（入口/时间线交互/W02 联动/隐私哨兵/单份与对比报告下载/窄屏/零外部请求）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w06-browser-acceptance.cjs 2>&1 | tee evidence/w06-browser-acceptance.log

echo
echo "[11/26] W07 统一可观测性核心/协议/覆盖缺口/跨线对齐/对比报告/隐私与静态审计单测"
node --test tests/w07-core.test.mjs 2>&1 | tee evidence/w07-core-tests.log

echo
echo "[12/26] W07 真实跨线采集两轮（A/R/H/iOS 已有/W 侧只读检查 + V/T/D/W 缺口；无网络、无覆盖）"
node tools/w07-collect.mjs --profile all --out evidence/w07-real-round-1.json 2>&1 | tee evidence/w07-collect.log
node tools/w07-collect.mjs --profile all --out evidence/w07-real-round-2.json 2>&1 | tee -a evidence/w07-collect.log

echo
echo "[13/26] W07 CLI 安全/受控状态（失败/超时/取消/资源缺失/脱敏/输出边界/符号链接与命名保护/H 只读核验）"
node --test tests/w07-cli.test.mjs 2>&1 | tee evidence/w07-cli-tests.log

echo
echo "[14/26] W07 隔离浏览器验收（入口/覆盖缺口/真实与合成导入/筛选到任务日志/W01/W02/W03/W06/脱敏报告下载/窄屏键盘/零外部请求）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w07-browser-acceptance.cjs 2>&1 | tee evidence/w07-browser-acceptance.log

echo
echo "[15/26] W08 工程质量中心核心单测（档案白名单/稳定身份/多轮回归/合成演示/本地检查摘要/独立 Schema）"
node --test tests/w08-core.test.mjs 2>&1 | tee evidence/w08-core-tests.log

echo
echo "[16/26] W08 CLI 与真实三轮 W07 采集/归档/报告（追加新档案、项目级 summary.json 独立分析、只读复验、输出边界）"
node --test tests/w08-cli.test.mjs 2>&1 | tee evidence/w08-cli-tests.log
node tools/w07-collect.mjs --profile all --out evidence/w08-real-receipt-3.json
node tools/w08-quality.mjs archive --receipt evidence/w07-real-round-1.json --receipt evidence/w07-real-round-2.json --receipt evidence/w08-real-receipt-3.json \
  --out evidence/w08-real-archive-3rounds.json --report-dir evidence/w08-real-report-3rounds

echo
echo "[17/26] W08 隔离浏览器验收（入口/合成多轮/真实三轮/档案导出回读/项目摘要独立/定位 W07-W01-W02/窄屏键盘/零外部请求）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w08-browser-acceptance.cjs 2>&1 | tee evidence/w08-browser-acceptance.log

echo
echo "[18/26] W09 分线巡检与告警核心单测（固定基线/防抖/失败复验/恢复复发/幂等跨日/裁剪/回放隔离/Schema 与静态边界）"
node --test tests/w09-core.test.mjs 2>&1 | tee evidence/w09-core-tests.log

echo
echo "[19/26] W09 CLI 测试与真实短间隔三轮 W07 白名单巡检（参数/并发锁/取消/输入安全/状态延续/回放/合成演示/落盘报告）"
node --test tests/w09-cli.test.mjs 2>&1 | tee evidence/w09-cli-tests.log
W09_REAL_DIR="evidence/w09-patrol-real-$(date -u +%Y%m%dT%H%M%SZ)-$$"
node tools/w09-patrol.mjs --runs 3 --interval-ms 1000 --retests 1 --out-dir "$W09_REAL_DIR" --task-id "acceptance-$$" 2>&1 | tee evidence/w09-real-patrol.log

echo
echo "[20/26] W09 隔离浏览器验收（真实与合成导入/过滤/详情复验对照/日报导出回读/零网络/窄屏键盘/证据截图）"
W09_REAL_PATROL_DIR="$W09_REAL_DIR" NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w09-browser-acceptance.cjs 2>&1 | tee evidence/w09-browser-acceptance.log

echo
echo "[21/26] W10 门禁核心单测（策略/四态/四组本地检查/W09 截止口径/预算单位/限时豁免/跨报告/回读安全/Schema 与静态边界）"
node --test tests/w10-core.test.mjs 2>&1 | tee evidence/w10-core-tests.log

echo
echo "[22/26] W10 只读 CLI 测试（参数/退出码 0-10-20-30-1/实际 W09 白名单产物缺证/路径安全/脱敏/导出回读）"
node --test tests/w10-cli.test.mjs 2>&1 | tee evidence/w10-cli-tests.log

echo
echo "[23/26] W10 隔离浏览器验收（真实导入/合成样例/模式策略/筛选详情/豁免审计/跨报告/导出回读/窄屏键盘/零网络/截图）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w10-browser-acceptance.cjs 2>&1 | tee evidence/w10-browser-acceptance.log

echo
echo "[24/26] W11 自动化流水线核心单测（受限计划/DAG/版本化回执回读/归档与清单/脱敏与篡改拒绝/严格历史对比恢复正反例/预检与人工时钟不可交付/runId 与 Git 指纹守卫/合成演示/静态边界）"
node --test tests/w11-core.test.mjs 2>&1 | tee evidence/w11-core-tests.log

echo
echo "[25/26] W11 CLI/引擎验收（只读计划/受控四组夹具仅测试/真实 local_checks synthetic 部分 suite 证据/真实 W09 延续新增主巡检/真实 W09/W10 闭环/严格恢复重跑门禁归档清单与符号链接/失效拒绝/受控 Git 漂移模拟/并发/超时重试/取消清理/锁重入/回执导出回读）"
node --test tests/w11-cli.test.mjs 2>&1 | tee evidence/w11-cli-tests.log

echo
echo "[26/26] W11 隔离浏览器验收（入口/合成演示/真实 synthetic 执行与真实摘要导入/筛选详情严格对比/导出回读/篡改拒绝/窄屏键盘/零网络/截图）"
NODE_PATH="${NODE_PATH:-$(npm root -g)}" node tests/w11-browser-acceptance.cjs 2>&1 | tee evidence/w11-browser-acceptance.log

echo
echo "全部验收通过。证据目录：$ROOT/evidence（真实 W09 巡检证据：${W09_REAL_DIR}；W11 测试可用显式环境变量 W11_TEST_EXTERNAL_PARENT 指定 SSD1 外部真实父目录；W10 浏览器导出/截图/报告：desktop-w10-gate.png、narrow-w10-gate.png、w10-gate-report.redacted.json/.md、w10-browser-report.json；W11 真实 synthetic 闭环证据（部分 suite，不冒充四组）：w11-real-receipt.redacted.json/.md、w11-real-archive.redacted.json、w11-real-checklist.json/.md、w11-real-events.jsonl、w11-real-synthetic-receipt.redacted.json/.md、w11-real-synthetic-summary.json；W11 浏览器导出/截图/报告：desktop-w11-pipeline.png、narrow-w11-pipeline.png、w11-receipt.redacted.json/.md、w11-delivery-checklist.json/.md、w11-comparison.redacted.json/.md、w11-browser-report.json）"
