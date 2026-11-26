# AVA-A8 原生流式正文连续显示与落后恢复

A7 两轮真实试航已完成，首轮曾从 44 个 UTF-16 单元退到 22 个，终态全文正确。A8 在 macOS arm64、锁定 DSH 和 IPv4 loopback SSE 上复现。夹具控制生成、原生轮询和响应返回时机，只暂停自己启动的 Core。正式试航配置继续停用。[A7 实测](avatar-a7-live-dialogue-acceptance.md) · [Issue #85](https://github.com/lgw2023/U-AETHERIA/issues/85)

## 原生读取落后

SSE 发出 127 个片段，含中文、换行和 emoji。先显示首段，再暂停原生读取，分别追加 24 项与 100 项。两次恢复时回合仍在生成。第一次落后超过每页 16 项，第二次超过 64 项缓存。旧实现遇到 omitted 将已有正文改为省略号，再拼接最新一页。下表按原生 text storage 的实际刷新顺序记录。摘要取可见正文 UTF-8 的 SHA-256 前 12 位，前缀判定使用完整字符串。

| 版本 | 刷新序列（水位 / 可见 UTF-16 长度 / 内容摘要） |
| --- | --- |
| 修复前，水位为 Core 片段序号 | 1 / 120 / `a8dead2f2ab7` → 17 / 184 / `902fe68c9215` → 25 / 216 / `f020ed9bffa4` → 77 / 65 / `44b2497fd5a1` → 93 / 129 / `a1bb188d76d2`。末两次缺失前文。 |
| 修复后，水位等于 UTF-16 长度 | 120 / `a8dead2f2ab7` → 216 / `f020ed9bffa4` → 616 / `3a6bf8b941bf` → 625 / `7f0c16ceb123`。重开仍为 625，逐次匹配源文本前缀。 |

## 上游传输缺口与恢复

独立 socketpair 驱动实际 bridge 回调且暂停读取，4,000 个微片段仅收到 888 项。独立 Peer 接收 96 项时队列保留 48 项。两组均在控制通道读取完整前缀，重复读取、续写和 attempt 替换逐字核对，8,001 个 emoji 的临时正文封顶于 8,000 个、16,000 个 UTF-16 单元。

端到端另用真实 DSH 处理 SSE。先产生 192 个小片段，Peer 实际跳过片段，bridge 跳过数为零。再产生 4,000 个小片段，bridge 达到待写阈值。两次恢复的原生正文分别是正确的 261 和 5,594 单元前缀。每次实际跳过数取自生成 attempt 和接收连接的计数，随本机调度变化。该回合只有一次 Provider 请求。

## 已恢复的完整正文

bridge 在两个传输丢弃点之前维护一份有界前缀。原生在同一作用域、Core 代次和 attempt 内接受延伸现有正文的完整快照。试验在取得 616 水位后继续生成到 625，随后放行旧快照。关窗再开另有一次旧窗口请求迟到，原生按窗口修订号丢弃响应。全新 Renderer 只读恢复同一活动回合，完成后原生仅显示一次持久助手全文。恢复已归档的角色或会话会推进对应权限或会话版本，旧 attempt 的临时正文继续撤下。授权失效、归档、取消、失败、A6 纠正和停止使用仍按 Core 终态撤下文字。[私有 IPC](../specifications/process-ipc.md#ava-a8-本机正文前缀)

## 本机复现与私有证据

使用 Python 3.12、Node 和锁定版本的 DSH。设置 `DSH` 指向锁文件安装的 `@deepseek-ai/dsh/lib/bin.js`，`OUT` 指向仓库外私有目录。从夹具提交 `8621fdb` 运行前两条命令可重现修复前行为。其余命令在受验提交上运行。

```sh
umask 077
export PYTHONPATH="$PWD:$PWD/spikes/avatar"
python3.12 -Bm m0.tests.stream_pressure --baseline
caffeinate -di python3.12 -B spikes/avatar/pet/stream_continuity_acceptance.py --baseline --dsh "$DSH" --output "$OUT/before"

python3.12 -Bm m0.tests.stream_pressure
caffeinate -di python3.12 -B spikes/avatar/pet/stream_continuity_acceptance.py --dsh "$DSH" --output "$OUT/continuity"
caffeinate -di python3.12 -B spikes/avatar/pet/stream_continuity_acceptance.py --transport --dsh "$DSH" --output "$OUT/transport"
caffeinate -di python3.12 -B spikes/avatar/pet/live_dialogue_acceptance.py --dsh "$DSH" --residency --output "$OUT/resident"
python3 scripts/local_checks.py
```

私有索引位于 `avatar-a8-85/`。修复前 `before/summary.json` 和 `pressure-before.jsonl` 保留缺口与逐次正文。最终提交目录下 `continuity/`、`transport/` 保存源文本对照、原生 JSONL 和水位，`resident/preflight.json` 关联当前 Space、遮挡状态、赋图与回执。`resources.jsonl`、`window-links.json` 和 `prefix-samples.json` 以同一 Renderer 和窗口关联跟随进度、资源和读取计数。常驻在两轮合成对话完成后计时，活动流恢复另以受控突发单独测量。最终 PR 记录实测时长、退出清理、各专项和四组门禁，原始数据库、正文和日志留在本机。此次范围为本机 AppKit 与 M0 私有通路。
