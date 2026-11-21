# Project Neko 本地定制与设计依据

复核范围从 2026-11-03 的 macOS 本地安装版 `0.9.1.0` 到 `local/desktop` 的 `9424a405e4258db86b4836a30da224192446fa63`。首个本地源码改动为 `db2991c7`。11 月 9 日的 `bf8aefed`、`27733596` 和 `4f7aa3e8` 将早期运行包补丁补录到源码。对照的官方主分支为 2026-11-21 的 `c39e7144`，共同祖先为 `d597dae4`。本地独有 167 个提交，含合并。以下短提交号和源码路径用于在相应 Neko checkout 复核。[官方对照版本](https://github.com/Project-N-E-K-O/N.E.K.O/commit/c39e7144a9a29e47a404f7a69691f3f609f247a8)

## 本地改动与规格落点

| 改动 | 可复核证据 | U-AETHERIA 设计落点 |
|---|---|---|
| 紧凑聊天、保持桌宠按钮可点、多屏菜单和静默启动 | `db2991c7`、`34171737`、`5f093938`；`static/css/local-compact-chat-size.css`、`local-desktop-ui/desktop-shell/` | [桌宠窗口](../../ui-ux/screens/macos-pet-window.md) · [发布清单](../../operations/release-checklist.md) |
| 清显示、清上下文、共享近期窗口、模型切换及图片附件凭据 | `e1a5ed94`、`31e4f102`；`utils/conversation_window.py`、`utils/image_attachment_context.py` | [对话与历史](../../product/feature-specifications/DIA-001-dialogue.md) · [现有窗口配置快照](README.md#近期对话窗口) |
| 历史过滤、游标分页、跨天连续播放、按消息删记录 | `b8280bed`、`31dad131`、`58c1d861`、`78e79d17`、`bee4294d`、`784131ef`；`docs/design/chat-history-browser.md`、`tests/unit/test_chat_message_deletion.py` | [macOS Chat](../../ui-ux/screens/macos-chat.md) · [删除传播](../../database/deletion-and-propagation-matrix.md) |
| 原文召回、查询与文档编码隔离、两路检索合并 | `48b46ded`、`bf8aefed`、`7e049753`；`utils/embedding_tasks.py`、`tests/unit/test_embedding_task_prompts.py` | [记忆检索](../../backend/memory-extraction-and-retrieval-policy.md) |
| 离席停搭话、真实用户活动恢复、投递前复查 | `bf8aefed`；`main_logic/activity/`、`tests/unit/test_proactive_away.py` | [主动决策](../../backend/proactive-decision-policy.md) |
| 按需读屏、授权代次、桌宠窗口独占采集；系统音频同片段重试 | `d7aa7b06`、`37bd5804`、`99475139`、`30ae720f`；`docs/design/screen-inspection-disclosure.md`、`tests/unit/test_chat_audio_retry.py` | [屏幕理解](../../product/feature-specifications/PER-002-screen-understanding.md) · [音频候选](../../specifications/audio-system.md) |
| 模型负责语义推理，执行层核对来源、授权、取消与实际回执 | `f4974777`、`7e049753`；`local-desktop-ui/MODEL_ROUTING.md`。搜索证据链始于 `a7c1fe2c`、`5e17e2cd` | [模型路由与工具执行](../../backend/model-routing.md) |
| 文本模型时段、可撤销订阅配置、自然回复节奏 | `793fa640`、`7ae22cb4`、`483b17d2`、`d1581daa`；`docs/model-schedule.md`、`tests/unit/test_natural_reply_profile.py` | [模型路由](../../backend/model-routing.md) · [人设表达偏好](../../backend/persona-schema-and-evolution.md#10-表达节奏和时段偏好) |
| 稳定的音乐对象类型、登录与歌单归属、取消、回执和按需听歌观察 | `69afd1fa`、`7e049753`、`ad71e459`、`a7d77755`；`docs/design/music-listening-context.md`。本机网络接口适配见 `02412f4a` | [模型路由的媒体验收样例](../../backend/model-routing.md#媒体扩展验收样例) |
| Live2D 待机和动作预约、三套衣装映射、最终表情和可见性 | `8f6ffd78`、`f5fec369`、`9624b7ae`；模型清单含 Origin、Lolita、Sister | [Live2D Spike](../../spikes/spike-b-live2d.md) · [固定衣装清单](https://github.com/lgw2023/N.E.K.O/blob/fbc4c567ac32b90f277bc103ed5cc789af0b6e49/local-desktop-ui/models/yui-outfits.json) |
| 原声重播、共享倍速、长回复分段与首段音频前恢复 | `0906a171`、`e70513e8`、`2f2ca096`、`367c0de3`、`9424a405`；`tests/unit/test_qwen_long_reply_tts.py` | [音频规格](../../specifications/audio-system.md) |
| 固定提交构建与发布、外壳独立回退、实机验收后恢复正常会话 | `8740ef46`、`e8ccea43`、`767d1c6c`；`local-desktop-ui/release.py` 与本机发布回执 | [升级与回退](../../operations/upgrade-and-rollback.md) |
| Docling 只读文件解析 | 本地工作区原型 `plugin/plugins/docling_reader/` 及 `tests/unit/test_docling_reader.py`，待安装验证 | [扩展 SDK 候选用例](../../specifications/extension-sdk.md#候选用例本地文档读取) |

## 2026-11-20 本机验收记录

以提交和回执名称在 Neko 本机归档中复核以下结果。新项目的 [端到端验收矩阵](../../quality/end-to-end-acceptance-matrix.md) 提供合成数据步骤和预期结果，执行状态为 Planned。

| 验收提交 | 回执定位 | 观察结果 |
|---|---|---|
| `78e79d17` | Chat Delete Acceptance 的 `receipt.json` | 目标从近期窗口、历史和语音归档移除。同文对照消息保留，原操作重试结果一致，模型从剩余上下文恢复。 |
| `bee4294d` | Chat Batch Delete 的 `acceptance.json` | 陈旧选择整批拒绝。调换选择顺序后的重试沿用原结果，未选消息与音频保留。 |
| `9424a405` | Qwen Voice 的 `acceptance.json` 和 `browser-acceptance.json` | 源码、构建、安装和运行提交一致。隔离回复包含 34 段音频，实际自动播放和原声重播均前进。测试记录清理后验证了原上下文及录音恢复。 |

## 已进入官方主分支的贡献

| 上游已合入 | 本地增量或新项目验证用途 |
|---|---|
| [仅清显示 #3619](https://github.com/Project-N-E-K-O/N.E.K.O/pull/3619) | 清当前上下文、共享近期窗口和单条／多条删除 |
| [macOS 插件进程启动修复 #3626](https://github.com/Project-N-E-K-O/N.E.K.O/pull/3626) | 将安装态子进程启动与取消纳入新项目自己的 Host 验收 |
| [图片历史清理 #3675](https://github.com/Project-N-E-K-O/N.E.K.O/pull/3675) | 跨重启保留有界附件凭据，沿用本地窗口的来源边界 |
| [可移植备份和集成检查 #3669](https://github.com/Project-N-E-K-O/N.E.K.O/pull/3669) | 个人回归清单、固定提交发布、实机安装回执与外壳独立回退 |

官方后来也接入了内置 Sister 模型。本机三套衣装的表情、手势和动作映射仍按各自模型摘要验证。实际代码与素材引入按 [上游复用登记](../../references/upstream-matrix.md#引入登记) 评审。[官方 Sister 接入 #3577](https://github.com/Project-N-E-K-O/N.E.K.O/pull/3577)
