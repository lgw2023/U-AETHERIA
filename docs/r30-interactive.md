# 栖光 C03 · R30 本机交互候选 R01

Studio 继承 ecaba8e。主项目取 7e90263 上的 76a69889501b229b8c492142681b2689f569cf47，唯一功能增量为显式 --adapter mock --offline-dialogue。每次创建私有空目录、独立 Host、Core 和测试身份。不得指向日常配置。关闭菜单栏「栖光 R30」即可退出，旧候选保持独立。DeepSeek P0，生产组合 QIGUANG-C03-R09-FULL-BODY-D36。

从两个干净工作树构建。沿用 R29 本机九项输入和 Python 依赖，H 指向主项目独立分支。输出路径需足够短以容纳 macOS Unix socket，使用 SSD1 新目录。

```zsh
python3 -m adapters.native.bundle "$OUT" "$H" "${input[@]}"
open "$OUT/Qiguang-R30.app"
# 退出后分别执行。dialogue 会播放语音、采集自身窗口及测试聊天控件。
open -n -W "$OUT/Qiguang-R30.app" --args dialogue
open -n -W "$OUT/Qiguang-R30.app" --args lifecycle
R30_PAIRS=1 R29_EVENTS="$EVENTS" python3 -m adapters.native.pairs "${assets[@]}" "$OUT/pairs"
```

单击或菜单栏打开快捷聊天，拖动定位，右键打开候选菜单。「你好，栖光。」和「今天把那件事做完了。」有固定回复，其余普通输入使用通用离线回复。「这条只要文字。」「这条音频不可用。」「测试失败。」分别演练无语音、音频缺失、失败。快捷聊天取消运行中请求，菜单停止已起播语音。可切换两个会话或绑定离线对照角色，对照角色无栖光展示权。撤权实际归档测试栖光，恢复后选择有效会话或重新发送。旧权限的历史回合不会复播。仅开放聊天、绑定、重置上下文及候选菜单，设置等其他产品入口不接入。

## 授权边界

- 原生 QuickChat.mm 通过独立继承的 socketpair 调用 quick_chat.py。它通过私有 host.sock 调用 Host 及独立 Core。WorkshopLink 与 Catalog 沿用宿主逻辑。WorkshopFollower 的原生目标是既有 WorkshopPlayer 和 PetOutfits。此处单独实现它的轮询、失效、回执顺序，沿用原生 PetPanel 和 R24 像素桥。仅消费 Workshop 的语义投影，尚无正式 C03 outfit 票据或已签名资产授权。
- operation 标识请求，turn_id 与 source 投影由 Core 决定。conversation_id、context_generation、conversation_version、binding_generation、permission_version 和 core_epoch 分别校验。AppKit 窗口会话绑定一个 surface，revision 退休旧窗口授权，Catalog 发放 generation。一次授权可有多个 operation。只有确认提交的新请求允许 R29 在同一租约内换 operation。command_id 随意图变化，按 operation 和阶段去重。回执仅对有匹配原生提交确认的 Think 返回 visual_committed。窗口断开后旧 Host 已退出时无法回送 retire，清本地状态并等待新授权。LOCO generation、ticket、serial 和 GPU sequence 互相独立。
- 文本 thinking 表示等待，speaking delta 仅结束等待。仅在 Workshop 验证有效且 get 终态 completed、固定回复匹配时加载相应 R28 夹具。唯一 Web Audio 所有者用运行中的 AudioContext 时钟和 PCM 振幅驱动 R28，手工嘴形时间轴仍独立。回调核对 playback、generation、operation、时间和范围。失败、停止、替代、失效或退出关闭音源。无麦克风、外部 TTS 或 Provider。生产需要正式媒体授权与撤销、签名及部署验收，OD-010/011/012/015 保持开放。
- 默认启动无需源码工作树或服务预启动。应用包含两树的运行代码，依赖本机已有 Python、库和 SSD1 固定资产路径，采用 ad hoc 签名。交互测试用同一二进制的受限 QA 入口，默认关闭控件自动化和窗口采样。
