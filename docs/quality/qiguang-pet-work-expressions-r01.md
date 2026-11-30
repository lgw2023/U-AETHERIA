# 栖光工作装三表情与会话静态跟随 R01

工作装在桌宠和外观管理窗分别提供平静、自然微笑、认真。桌宠的成功衣装入口固定为 `work/W01`。手选与会话跟随都只改变当前桌宠画面。管理窗独立预览在未绑定、Core 断连、使用基础装或播放动作时均可用。[普通入口与样本生成](../../spikes/avatar/pet/README.md#工作装三表情与会话静态跟随) · [机器索引](qiguang-pet-work-expressions-r01.json)

## 原件、运行包和样本

原件取自 #178 验收目录，逐张对照 #179 的文件摘要、字节数和完整解码 RGBA 摘要。三图均为 1086×1448 RGBA8，合计 3,103,828 字节。包内 W01 和静态 W01 逐字节相同，实际呈现复用静态图。E01、E07 均为工作装首稿，制作 ZIP 中的基础装参考图单独留档。[三图来源与映射](../art-direction/qiguang-work-expression-sources.json) · [原画验收](qiguang-work-expressions-c03-r01-2026-11-30.json)

| 交付物 | 字节数 | SHA-256 |
| --- | ---: | --- |
| 完整样本 ZIP（16 张唯一 PNG） | 16,776,709 | `3eb9bc27ddee6cfeaacce7a3fbe8668d24afe730f4c7c49a29fea30587e37ade` |
| 顶层 sample.json | 430 | `34cd5ed8ad5e6cc74a4549a82ca614ca114f6813dd8895fabe385a773bfcac25` |
| 工作装三表情 binary plist | 3,105,109 | `5fc5f6255971851f77b61dce9182aac1c7cfe687ab29d09cf7c5920fa44387bd` |

`qiguang-work-full-expressions` v1 的内容摘要为 `9f37b5d80e3c71327705b12c424e7a3be4c1941bfc8e5253d0023ae36496f8e5`，读取上限 4,194,304 字节。静态依赖为 `qiguang-work` v1、`work/W01`、`static-1` 和 W01 原件摘要。内容清单与本地制包提交、时间、路径分别登记。旧十四源动作仍使用两份原索引及 `e4836cea21b8e75b67fc2c5e14467eab98cee4c1aeaf893f0b360db005b59f0f`。

本机证据根为 `/Volumes/SSD1/u-aetheria-evidence/qiguang-pet-work-expressions-r01/`。下表中的相对路径均位于该目录。普通应用使用项目的 macOS ad hoc 签名、隔离资料和实际菜单及文件面板。可观测专项单独构建 Renderer，用窗口编号和进程归属限定截图与录像。

| 专项 | 核对内容 | 机器证据 |
| --- | --- | --- |
| 安装与兼容 | 单次选择完整入口，断连未绑定可导入。旧十四源只安装静态和动作，单列三表情状态。升级及健康重导保持旧文件 SHA、inode、ctime、mtime、账本和动作 revision。基础装旧版 writer 生成的文件与 #158 的实包摘要一致，当前 reader 直接读回八张。 | `install-integrated3/ui.jsonl`、`offline-integrated2/ui.jsonl`、`ordinary-upgrade/ui.jsonl`、`packages-release.jsonl`、`read-legacy.json` |
| 普通会话 | 管理窗明确启用自动，快捷聊天驱动 W01 → E07 → E01 → W01。每帧对照同窗手选图、原件和对应 command_id 的四阶段回执，核对 Core 所见 active ticket。 | `ordinary-integrated2/ui.jsonl`、`ordinary-integrated2/core-wire.jsonl` |
| 实窗像素 | 186×248 pt、372×496 pt 两档各检查浅深底及三图。12 张管理窗图和 3 张桌宠图与工作装原件逐图比较，同时纳入基础装同编号参考。恢复平静、停止、播完及从动作预览应用 W01 均逐像素比较全幅 RGBA。 | `pixels-native-integrated/results.json`、`pixels-native-integrated/window-contact.png` |
| 正常时钟 | 工作装十四相位 2820 ms 播放中重导健康样本，正常播完。基础装 32 相位 8360 ms 保留。两条实窗录像逐相位核对源图、代次、顺序及 PTS，并分别验 Stop。 | `native-integrated/{work,base}-clock.mp4`、`native-integrated/{work,base}-video.json` |
| 接管与独立预览 | 自动、手选、动作中的实际桌宠与管理窗独立。预览 E07 或动作后应用从 W01 提交。暂缓提交时顶部显示上一成功项。快速切换合并读取，旧绘制和旧回执失效。失败保留成功画面，包括从自动图接管时读取失败。 | `first-frame/cases.jsonl`、`native-integrated/cases.jsonl`、`handoff-integrated/cases.jsonl`、`settlement-integrated/summary.json` |
| 模式与失效 | 旧基础装 true 保留自动，旧工作装首次手动。工作装显式启用后重开读取新回合，手选与动作后仍手动。取消中回 W01，过期、断连、切会话和换角色退休旧命令。缺包不阻止正文完成，修复后同一轮思考可重新呈现。 | `modes-integrated/cases.jsonl`、`scope-integrated/summary.json` |
| 两窗口与退出 | 第二窗口确认基础装、默认形象或重新确认 W01，旧租期均无法回写。旧窗口退出后新租期有效。另测加载中退出、Renderer 重开和受控 Core 重启。Core 重启后的短测使用现有「重试恢复」重新取得作用域。 | `peer-exit-integrated/summary.json`、`settlement-integrated/summary.json`、`modes-integrated/cases.jsonl` |
| 数据和读取上限 | 检查安装、手选、跟随、失败及组件边界取消前后的完整 pet_outfits 记录。用户明确换装与受控聊天分别记录。破图、错衣装、摘要、依赖、超限和准备期变更均拒绝。稳定资源状态连续检查 300 次，整包读取增量为 0。 | `packages-release.jsonl`、`handoff-integrated/cases.jsonl`、`ordinary-integrated2/ui.jsonl` |

实际屏幕 backing scale 为 1。代理目视检查实窗拼图，三图的服装、发饰、全身边界保持一致，自然微笑与认真在眼眉和嘴形上可辨。原件映射、录像相位和返回零差由程序核对。本轮独立人工签收 0，新增原画 0，真实外部聊天 Provider 请求 0。书本动作仍由用户触发。

## 连续可见常驻

上海时间 2026-11-30T17:00:52.991+08:00 至 2026-11-30T17:30:54.816+08:00，同一 Renderer（PID 90662）和窗口 55678 连续可见 1801.829 秒。记录 61 份资源采样，稳定段 1774.0 秒，解码始终 5，赋图始终 12。单个 follower 累计读取 7201 次，峰值并发 1。稳定段动作计时器、回执积压均为 0。Renderer CPU 采样中位 0.8%、峰值 3.4%，RSS 峰值 113.1 MiB。退出后复核零加载、候选、临时图、绘制回调与回执队列，按所有权核销 8 个 PID。

## 并行整合与复测

连续常驻使用生产提交 `7feff753`。运行期间 A18 合并到 main，整合提交 `59838cc3` 同时保留 Host 的历史投影和衣装作用域转发。常驻使用的 follower、静态绘制与播放代码一致。整合后从新签名应用重走快捷聊天、普通导入、实际画面及双窗口租期，并复跑模式、绘制与提交阻断、资源修复、聊天取消、基础装跟随和两条正常时钟录像。

此前失败与中断按批次保存在证据根。开发失败批次的 loopback 数按受控回合与阻塞点重建，正式常驻和复测按本地 Provider 实际请求归集。[机器索引](qiguang-pet-work-expressions-r01.json) 收录逐批失败、原因、复测位置以及各类请求。本机 `delivery.json`、`final-gates/` 和 `merge-proof.json` 分别记录受测提交、四组门禁以及完整 Git 树对照。[PR #182](https://github.com/lgw2023/U-AETHERIA/pull/182) · [Issue #181](https://github.com/lgw2023/U-AETHERIA/issues/181)
