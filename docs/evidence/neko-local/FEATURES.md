# 本地功能索引

> N.E.K.O 本地分支的固定快照。见[来源及复核位置](README.md)。

本地语义路由重构（2026-11-13）：普通自然语言的操作选择、指代、否定和重试目标由现有模型判断。移除本地音乐关键词直达、按话术缩减 schema、旧搜索恢复、主动歌曲直达、回复文本改写、自动读屏/试听和历史查询意图解析。官方 BM25/关键词候选筛选、外部意图门控、OpenClaw 命令处理与渠道优先级保留。模型可根据最近 8 个音乐任务的编号、参数及结果选择重试；记录只在当前进程保留 30 分钟，不读取旧磁盘搜索缓存。详细边界见 `local-desktop-ui/MODEL_ROUTING.md`。

执行保障保留：非法分页值独立回退默认 offset=0 / limit=20；写入来源与操作授权由宿主注入，主动回合不能修改收藏；账号登录、歌单归属、精确目标、任务去重、过期回执、屏幕权限和回合所有权继续校验。模型选定播放后才登记请求，播放成功以匹配请求编号和队列票据的播放器回执为准；当前事实在普通回复与主动发言请求中动态提供，由模型解读历史失败与当前状态。

维护原则：可独立回退的修复独立提交，产品逻辑放在正常模块，安装与迁移代码放在本目录。旧本地提交及官方合并历史保留，不 squash 成无法追踪的大补丁。

合并接口与上游拆分索引：`local-desktop-ui/INTEGRATION.md`。`maintain.py review` 只读比较固定提交，列出双方重叠路径与上游高风险路径；重命名、脏工作区和暂存区保护由 `tests/test_maintenance.py` 覆盖，随 `regression.json` 的 maintenance 套件运行。

| 功能 | 主要代码入口 | 合并后的检查重点 |
| --- | --- | --- |
| 清屏双选、紧凑聊天与消息上限 | `frontend/react-neko-chat/src/ChatScreenVisibility*`、`static/app/app-react-chat-window/` | 保留仅隐藏与清上下文两种行为；保留官方消息同步接口；React 全套测试 |
| YUI 听歌与聊天优先 | `static/avatar/avatar-music-listening.js`、`music_ui.js`、`live2d-init.js` | 播放状态通知、聊天轮次取消、淡入/淡出；avatar_music_listening / music_player_close |
| Live2D 异步动作互斥 | `static/live2d/live2d-model.js`、`live2d-emotion.js` | SDK Idle/动作预约各自独立；真实 SDK retirement / expression exclusion 回归 |
| 菜单工作区边界 | `static/avatar/avatar-popup-common.js`、`avatar-ui-popup.js` | 多屏工作区、弹层位置；avatar_popup_work_area |
| TTS 完整回复与 URL 静音 | `utils/frontend_utils.py`、`main_logic/core/` | 流式切块、打断重置、链接邻接文本；tts_complete_reply / tts_text_strippers |
| Qwen 长回复语音 | `main_logic/tts_client/workers/qwen.py` | 按段落、句子或短语边界切分超限文本，同一语音会话连续播放并归档；`test_qwen_long_reply_tts` |
| 网易云云端库与默认收藏 | `plugin/plugins/netease_music/cloud*.py`、`brain/music_capabilities.py`、`utils/music_capability_context.py` | 完整操作目录由模型选择、查询与执行分离、任务编号重试、请求/队列回执校验、云端/本地收藏边界；插件目录、music_capabilities、cloud_music_routing 与 music_retry 回归 |
| 模型规划主动播放 | `brain/proactive_music.py`、`api_runtime.py`、`task_executor.py` | 模型选择歌曲与操作，正在播放/待播/冷却时不重复；proactive_music_plugin |
| 搜索语境参数 | `config/prompts/prompts_web_search.py`、`brain/task_executor.py`、`utils/web_search_context.py` | 两级模型都接收近期对话；筛选失败交完整可用工具给规划模型，搜索参数由模型填写并保留原话；回调核对证据且不承诺未调度重试；web-search-context |
| 搜索后续播 | `brain/music_continuation.py`、`app/agent_server/channels/user_plugin.py` | 仅授权播放、证据匹配、新轮取消、回执归属；search_music_continuation |
| ChatGPT 订阅接入 | `utils/chatgpt_auth/`、`utils/llm_client/chatgpt_client.py`、`main_routers/config_router/chatgpt.py`、`static/js/chatgpt_settings.js` | OAuth 就绪状态、账号可用模型及推理/速度档位、槽位保存与恢复、对话参数与语音隔离；chatgpt_provider / settings / subscription |
| 系统音频重试 | `main_logic/chat_audio.py` | 模型主动调用才录制，超时重试同一段录音，不重复录制；chat_audio_retry |
| 本地日夜时段 | `main_logic/tone_schedule.py` | 上海时区，夜间 19:30 至次日 09:00；不要被官方默认值覆盖 |
| 历史原文检索、搜索上下文、语音存档 | `memory/`、`utils/web_search_context.py`、已有 local 历史 | 同步/记忆更新时检查原文来源与用户数据隔离，按影响补充测试 |
| Electron 启动、退出、设置面板 | `desktop-shell/local.patch` 与 `manifest.json` | 与后端仓库分开维护；更新 Electron 安装包时基于新版本重放并验证，禁止直接覆盖旧 ASAR |
| 本地 Live2D 资源 | `asset-overrides.json`、`models/yui-sister/` | 资源哈希与表情源文件可追踪，二进制在外部维护资源目录 |
| Docling 文档读取 | `plugin/plugins/docling_reader/` | 默认不自动启动；只读允许目录；凭据与角色记忆拒绝；Docling 留在独立解释器；`test_docling_reader` |

截至 2026-11-10 已整合本次检查时的官方 `d597dae4`，保留当前本地功能提交。实际发布版本以运行目录的 `manifest.json` 和启动入口为准，不能只看开发分支判断应用是否已更新。

## Shared recent dialogue

Image turns retain their pixels when temporary prompt text is replaced after a reply.
The last two image-bearing turns remain available for live visual follow-ups; eviction
leaves an explicit attachment receipt instead of silently removing all evidence.
`utils/image_attachment_context.py` carries transcript-scoped attachment counts through the connector and hot-swap cache
into the durable dialogue window. Restart/priming and agent views render a bounded
receipt; display originals stay unchanged and no image bytes enter this sidecar.
Receipts record attached inputs, not successful inspection or invented visual summaries.
Explicit context reset also clears these records. Existing rows without attachment
evidence are not retroactively inferred from assistant claims. Regression:
`test_image_history.py`, `test_image_history_local.py`, `test_sync_connector_memory_lane.py`,
`test_turn_context_request_view.py`, `test_proactive_vision_screenshot_staging.py`.

The display, dialogue startup and plugin assessment share `dialogue_window.json` beside each character’s `recent.json`. `config/conversation_settings.py` defines the 30-message policy. The connector commits inert text at turn boundaries; process restart and session renewal recover the same role-labelled originals. Offline provider requests bound restored plus live dialogue to 30 messages while retaining system instructions and tool-call/result pairs. Startup/cache overlap is removed. Older archives and long-term persona/facts remain separate; initial migration imports only raw messages still present in recent.json, never archived or cleared messages. Explicit context reset clears both files after the existing settlement barrier; visual-only clearing does not. Historical messages are never dispatched on restoration. Tests: `test_conversation_window.py`, `test_chat_context_reset.py`, `conversation_window.test.cjs`.

## YUI expression and whole-track mood

`utils/music_mood.py` classifies bounded public lyrics or supplied tags through the configured emotion tier; `/api/music/mood` is independent of playback. No audio analysis, title-only guesses, chat or credentials are submitted. Results include source, confidence, dimensions and version. At most two jobs and six admissions/minute; duplicate jobs coalesce. Bounded 256-entry process cache lasts 24 hours (unknown/failure 5 minutes), keyed by classifier version, stable track ID and metadata. Restart clears it.

`avatar-music-mood.js` consumes the same Electron/Browser mirror snapshot as playback. It rejects late results after track/model replacement or pause, and uses the default pose below 0.6 confidence. `avatar-music-listening.js` retains chat/speech/interaction priority. `avatar-expression-diagnostics.js` is off by default: `nekoExpressionDiagnostics.enable()` samples the final Cubism input at 2 Hz, max 120 samples, in memory only; `.snapshot()` reads and `.enable(false)` clears it. No dialogue or signed audio URLs are captured.

YUI profiles opt into application after physics and scale the natural blink envelope instead of fixing eye openness. Mouth opening remains owned by lipsync. Install with `install_yui_profile.py --model <user-model> --emotions --apply --backups <external-backups>`. Existing custom chat mappings cause a refusal, not an overwrite. Profile backups contain the original model JSON, overwritten expressions and a receipt listing new files. Roll back with the backed-up model and expressions while the app is stopped; remove only newly created files listed in that receipt. Application rollback uses the separate release receipt.

Regression: music_mood (backend), avatar_music_mood, avatar_music_listening, live2d_expression_lipsync and music_player_close. Live visual acceptance is recorded externally under migration records, not inferred from unit tests.

Chat emotion analysis (`main_routers/system_router/emotion.py`) accepts subscription authentication without a literal API key, like the shared client factory. It preserves the missing-key error for API-key providers. This was confirmed by the live desktop endpoint rejecting the configured subscription provider while song classification worked. Tests: `test_emotion_subscription.py`, emotion reaction evaluation and zh-TW regression.

## Scheduled text providers

Integrated the existing scheduled-model commit `615abeef` into the canonical desktop branch. User-owned `config/model_schedule.json` selects seven text tiers by Asia/Shanghai time; day 09:00–20:30 uses the configured ChatGPT subscription, night uses the existing DeepSeek key. New requests and idle reply boundaries resolve the route; active replies retain their client. Vision/audio/TTS and manual core configuration stay independent. Details: `docs/model-schedule.md`. Regression includes boundary/auth isolation, conversation cancellation, game clients and proactive reply paths. No credentials are stored in source.

## YUI gestures at desktop size

All three installed outfits (Origin, Lolita, Sister) now share `models/yui-common/` with audited MOC hashes in `models/yui-outfits.json`. Release preparation installs the built-in outfit mappings after archive extraction; Sister remains a backed-up user-model installation. The original motion groups remain available. `tests/unit/test_yui_profiles.py` covers installer safety/idempotence; `tests/unit/yui_outfit_render.test.js` checks all profiles against the real tracked Origin/Lolita MOCs at the final Cubism update, including hand state and full natural blink. The installer implementation lives in `scripts/install_yui_profile.py`; the local entry point remains compatible.

`avatar-expression-performance.js` adds bounded posture/hand animation and face-anchored tear/anger accents to explicitly authored `NekoPerformance` profiles. Lifetime belongs to the active manual expression; switching, clearing, or model teardown disposes SVG accents and motion together. Pointer events remain transparent; reduced-motion preference freezes accent/gesture animation. Native heart, mouth-cover and raised palms distinguish silhouettes; no unsupported fist or face-cover rig is claimed. Actual parameter/motion findings are in `models/yui-sister/README.md`. `live2d_expression_performance.test.js` exercises the real file-load → final Cubism draw path, blink preservation, face movement/scaling and retirement.

## Current-turn listening observation

`static/avatar/avatar-listening-context.js` takes a one-shot snapshot before ordinary composer text starts a reply. The existing partition-aware music bridge requests the actual pet window's observation (300 ms bound), matching the playback and request IDs. It records bounded song metadata, classifier source/confidence/version, and only recent final-render face/hand parameters; tears additionally require a connected, visible, nontransparent SVG drop inside the viewport. No diagnostic switch or polling is needed. Pause/end/change invalidates pending and captured snapshots, including pause/resume of the same playback. Missing pet, hidden model, unknown classification and in-progress transitions omit unconfirmed facts.

`main_logic/listening_context.py` checks player-confirmed identity/state/time again at actual dispatch, renders short natural sentences using the current character name, and offers them through the turn-scoped `read_listening_context` tool. `read_music_state` similarly reads current player authority only on demand; routine passive player receipts no longer enter the next unrelated reply, while explicit first-play announcements and errors remain deliverable. User text, persona, history and memory inputs stay unchanged; no callback or proactive response is created. Online song classification remains lyrics/tags inference, not audio analysis. Avatar-expression/gesture questions no longer implicitly request a fresh system-audio recording; explicit listening requests keep the existing audio path. This entry point covers ordinary typed composer turns; realtime voice and synthetic/visit inputs do not receive this snapshot.

Regression: `avatar_listening_context.test.cjs`, `live2d_expression_performance.test.js`, `test_listening_context.py`, `test_turn_context_request_view.py`, `test_turn_context_providers.py`. These include actual Cubism parameters, cross-window invalidation, core dispatch after awaits, real offline provider-request/history boundaries, and absence from the following turn.

Desktop compatibility: the music preload listener must survive cancelled
`beforeunload`/HTTP 204 navigation. The installed shell migration and independent
rollback are tracked in `desktop-shell/README.md`; its actual preload regression
is `tests/music_bridge_lifecycle.test.cjs` under this directory. Backend snapshot
timeouts and validation remain unchanged. The ordinary release tool does not
repack or overwrite the desktop shell.

公开提交整理：听歌现场文案按当前轮语言选择简中、繁中、英语或日语；`NEKO_MUSIC_MOOD_ENABLED=0` 可关闭歌词和模型请求。播放器所属连接断开时清除已确认状态，保留 PR 分支已有的终态补发、队列重试与暂停后继续播放能力。前端边界用例纳入官方 Node CI。详见 `docs/design/music-listening-context.md`。

## 消息语音重播

`main_routers/voice_archive_router.py` 只读本地语音库，以消息 record ID 或实时 turn/speech ID 精确关联。React 的 `MessageVoiceReplay` 在完整聊天与紧凑历史气泡右侧提供播放/停止按钮，互斥播放、取消过期请求、离开界面停止，缺失和不完整录音有明确提示。播放按钮附带倍速：原速、1.25、1.5、2、3，选择记在本机并同时作用于聊天重播、聊天记录，以及新回复的自动语音；播放中切换会立刻改变当前手动片段。自动语音在加速时改走和手动重播相同的浏览器播放器，保留原声并只改变速度，声音只从这一路播出。没有重新合成、文字相似度匹配、记忆写入或同步上传。回归包含 archive/router Python 测试与 React 交互测试。

## 聊天记录浏览器

共享聊天窗口的官方工具轮盘内新增聊天记录入口，支持角色、归档日期、关键字、发言人过滤和原文上下文定位。设置保存排序与时间显示。产品实现位于 `services/chat_history/`、`main_routers/chat_history_router.py` 和 `frontend/react-neko-chat/src/ChatHistory.tsx`。设计与范围见 `docs/design/chat-history-browser.md`。

聊天记录采用每批 30 条的滚动增量加载，按日期或全部日期持续浏览；可变高度虚拟列表限制 DOM 数量，保留上下文返回位置。回归新增 `useHistoryFeed.test.ts` 和 `HistoryResults.test.tsx`，随既有 chat-ui 套件运行。

聊天记录语音回顾复用原始语音归档的 recordId，只给有音频的消息显示播放入口。设置中的“语音自动连播”默认开启并持久保存，点击一条语音后从该条继续；关闭时播完当前整条即停止。日期仅限制翻阅列表，连播保留角色/关键词筛选，按 timestamp、id 从早到晚跨天读取，每批 30 条，音频逐条加载；暂停/继续、停止、当前对话定位与实时语音互斥由对话框级播放器管理。回归覆盖 `test_chat_history_voice.py` 与 `useHistoryPlayback.test.tsx`。

## Compact screen inspection

Desktop requests and receipts stay with the Pet socket owner. The shell's existing
capture boundary excludes independent Chat mirrors, preventing their unsupported
capture replies from winning against the native owner. The separately backed-up
`screen-inspection-owner.patch` and `screen_inspection_owner.test.cjs` track this
integration under `desktop-music-bridge` in the release regression manifest.

`read_current_screen` is the sole visual tool. Window/crop usage appears in results;
released images carry a short restart receipt instead of a recurring system notice.
See `docs/design/screen-inspection-disclosure.md` for real-model results and limits.
Regression: `test_screen_inspection_disclosure.py`, `test_screen_inspection_streaming.py`
and `tests/local_update_20261109/test_inspection.py`. Optional empty screen fields
are ignored before routing overview/window/crop requests; nonempty conflicting
targets remain invalid (`test_screen_inspection.py`).

## 屏幕分享情境提示开关

`activityContextPromptEnabled` 在网页主动搭话设置与桌面“搭话”设置中独立控制工作/娱乐询问；默认开启、服务器保存、跨窗口同步，关闭会撤下已有提示，保留屏幕分享及搭话来源。通用实现和测试单独提交上游，Electron 适配保存在 `desktop-shell/context-prompt-setting.cjs`，通过 `prepare-context-prompt.mjs` 生成逐文件验证的候选包。

回归：`tests/unit/test_activity_context_prompt_setting.py`、`tests/frontend/activity_context_prompt.test.cjs`、`local-desktop-ui/tests/context_prompt_shell.test.cjs`。桌面测试通过 `NEKO_TEST_DESKTOP_ASAR` 指定候选归档。


2026-11-13 历史与设置修复：MMD 通过 overrides 注册弹窗刷新钩子；读取提示偏好后重新检查外部路由。聊天历史在完整模式工具栏和窄布局菜单均可进入，慢扫描返回续读游标，助手备注遵循可见文本边界。历史设置新增“保存语音录音”开关，默认关闭且适用于全部角色；录制端与回放端共同维护，voice_archive 纳入用户数据迁移。原有导出工具保留。新增回归包括 test_voice_archive_recording.py 与 FullChatHistory.test.tsx。

2026-11-13 PR 补齐：订阅客户端接入 browser-use、登录恢复、输出预算终态和用量记录；读屏清理窗口清单、校验采集拥有者与撤销代次；Live2D 装饰跟随模型容器可见性并协调眼睛控制；音乐保留本地红心歌单、请求回执、队列续接，同时加入八语言提示、写入来源验证、歌手及曲目 ID 传递。通用插件参数保留字段说明和有界对话，检索使用截断前输入，粗筛对话只发送一次，外层取消传播。维护工具验证源码与未跟踪文件快照。静默启动外壳支持启动中重新唤出进度、保存异常恢复和键盘焦点恢复。

回归清单新增订阅审查、插件上下文、音乐回执、读屏原生桥合同/浏览器及实际 ASAR 静默启动行为测试。安装与实机验收记录保存在外部 `output/pr-local-install-20261113`。用户要求的完整本地交付流程写入 AGENTS.md。

本次实机补修还将紧凑/完整聊天 preload 的清理延后至 pagehide，避免取消导航后代理失效、两窗口争用 WebSocket。外壳独立备份安装，实际 ASAR 入口回归加入 desktop-music-bridge。

2026-11-13 定向整理：保留日夜人设、动态回复分档、网页摘录、离席策略与资源映射。playlist.search 新增 search_type=playlist/artist/song，默认只查歌单，禁止根据同名结果改换对象类型；类型进入任务记录，重试保留原参数。recall_memory 同时查询原文和整理后的记忆，在统一预算内标明来源、状态及截断，由模型结合问题判断。音乐队列通知提供结构化执行事件，移除本地固定台词开关与句式约束；准备队列和提交命令仍不能替代播放器成功回执。回归覆盖对象碰撞、空结果、两路记忆与单路失败、总预算、事件事实和旧固定话术开关不再绕过模型。

## Plugin timeout context compatibility

Oversized timeout values fall back to the declared entry timeout (including an
explicit unlimited timeout), or the configured default when the declaration is
missing/invalid. Host-owned music authorization stays authoritative, and building
context does not mutate caller arguments. `test_cloud_music_routing.py` covers all
four fallback cases in the local executor; both it and `test_screen_inspection.py`
run in the existing `local-python` regression group.

## Natural reply pacing

Characters opting in through the legacy `句数按这一轮变` marker or the new `回复按内容自然收尾` marker receive content-led pacing guidance. The same opt-in uses the existing daytime notice from 09:00 until 19:30 Shanghai time, and a night notice from 19:30 until 09:00. The night notice keeps ordinary replies short and asks for a fuller account when the turn is intimate or the user asks for more. Neither notice classifies keywords or copies previous replies. Explicit user requests can still call for detail. The original user message remains in history. Tests: `test_reply_length.py`, `test_natural_reply_profile.py`. With the application stopped, `normalize_reply_profile.py --characters <characters.json> --name <character> --backups <external-directory> --apply` backs up and migrates the known legacy language-style and Length fields; other character data and memory are preserved. Persona card facts refresh through the existing card synchronization.

Listening relevance fix (2026-11-17): mood/gesture observations are read on demand through the existing tool loop and expire after the reply; live playback authority stays with leading system context. Prompts restrict music details to relevant conversation and keep pet gestures separate from user emotions. Tests cover multi-provider tool turns, non-persistence and unrelated/related real-model acceptance.

### 2026-11-17 音乐评审修复

- 云端查询与播放返回通过 SDK 声明字段校验；用户请求的本地歌单结果触发回复，队列就绪与普通结束保持安静。
- 主动搜索和恢复播放同样检查占用与拒绝冷却；角色名以执行器会话为准。
- 听歌快照跨窗口按角色匹配；播放器按缓冲和实际进度判断断流，推荐卡回传规范网易云歌曲 ID。
- 回归覆盖 `test_cloud.py`、`test_proactive_music_plugin.py`、`test_listening_context.py` 和两组前端行为测试。独立 PR 的 NekoClaw 结果投影修复适配官方新架构，本地既有结果路径保持同等云端分页预算。
