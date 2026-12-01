# AVA-A22 模型生成主动陪伴专项验收

## 用户如何授权和撤销

先绑定角色与会话，在「文字服务…」核对并启用接收方。在「主动陪伴…」勾选角色、选择「模型生成短句」、设置频率和有限总额度，再点「保存」。独立核对页列出实际角色、Provider、模型、Messages 地址、凭据来源与可用性、发送类别、已用和剩余额度、输出上限及勿扰规则。「授权并启用」只允许未来符合条件的调度机会生成。查看、取消、保存、启用均无测试请求。

「暂停 1 小时」「暂停 4 小时」和「恢复搭话」作用于当前角色。取消启用勾选并保存可关闭，选「本机固定短句」并保存可继续使用 A21。新角色默认关闭。v15 升级保留本机模式、原设置、冷却、事件和操作回执。日常频率仍为 1、3、6 小时。

## 数据、额度和出站边界

模型请求包含固定指令和一个文本块，块中只有 `scheduled_check_in`、名称、语言。普通路由和主动授权同时允许时，才加入当前有效的 `expression_style`、`interaction_preference`，各含字段名、值及适用场景。派生字段回查原 MemoryVersion 与来源资格。历史和草稿、角色长描述、记忆原文、关系与情绪、观察、文件、内部 ID、来源链和精确时间均未进入主动正文。凭据仅由执行链放入请求头。使用 A17 注入格式的合成 Host 验证了 Keychain 来源与代次、错误目标和变更后的重新核对，主动 HTTP 为 1。实际签名与钥匙串恢复单独从安装点验证。见 `credential-matrix.json`。固定指令要求自然问候或交流邀请，禁止虚构对用户工作、情绪、身体或经历的观察。

总额度取 1–8 次，单次输出上限取服务限制和 128 tokens 中的较小值。独立账本在出站前以原事件准入。用量归属 Owner、实际资料域、角色和接收方。停用、回切、冷启动、失败和 Unknown 均保留累计值。已观察到接收方或凭据发生变化会使授权失效，恢复旧凭据仍须显式核对。事件从 A21 最近 256 条中淘汰后，留存的 attempt 仍计入额度。

锁定版 DSH 会向内部输入附加工作目录和时钟说明。transport 仅用获准的文本块重建实际 POST，实收正文未含这些说明。受控 DSH 采用单独 Session，记录事件、attempt、原租约、角色与会话代次、设置版本、获准字段和两个摘要。DSH 在 Core 最后一次资格检查前登记 SQLite 数据版本。在 `BEGIN IMMEDIATE` 内核对版本、活动事件、实际路由和凭据、冻结摘要及截止时间，调用唯一获准的 fetch 后立即提交。事务期间没有等待网络响应。先结算的撤权阻止本次出站。已发出的 POST 仍计入额度，后续取消终止本机处理和投递。用户回合先入独立普通账本，Core 清理主动任务后再运行普通推理。

有效结果为单段 `speak`（最多 120 个 Unicode 码点）或 `silent`。短句在终态验证后才交给原生控件。失败、超时、格式不合、额度耗尽均静默。授予生成权限、成功生成、原生实际展示分别有独立证据。主动短句进入陪伴账本。「继续聊天」回原会话，由用户另行输入并发送。

## 可复现实验

macOS 26.5.1 arm64，Xcode 26.6，项目 Python 3.12.13，Node 26.3.0 和锁定的 DSH 0.2.2-rc.5。基线为已安装 A21 `c01f7001194bcd941599c4b638164119ba17119c`。原始证据位于本机 `/Volumes/SSD1/.aetheria-a22`，AppKit 和独立资料位于 `~/.aetheria-a22`。下列命令的 `DSH` 指锁定 SDK 入口，`OUT` 是新的本机输出目录。正式段单独使用签名验收包、隔离的 AppKit 显示器、真实调度和 loopback 文字服务。

```sh
export PYTHONPATH=.:spikes/avatar:spikes/avatar/pet
python3 -B -m unittest m0.tests.test_proactive_generation m0.tests.test_proactive
python3 -B -m m0.tests.proactive_generation_integration --dsh "$DSH" --output "$OUT/dsh.json"
python3 -B -m m0.tests.proactive_generation_races --dsh "$DSH" --output "$OUT/races.jsonl"
python3 -B -m m0.tests.proactive_generation_transport --output "$OUT/transport.jsonl"
python3 -B -m m0.tests.proactive_generation_cold --dsh "$DSH" --output "$OUT/cold.json"
python3 -B spikes/avatar/pet/proactive_acceptance.py --model --residency --interval 20 \
  --dsh "$DSH" --app "$QA_APP" --output "$OUT/resident"
python3 scripts/local_checks.py
```

## 专项结果与代码自审

| 规则 | 实测结果及证据 |
| --- | --- |
| 旧数据、默认及轻量管理 | v15 以真实旧架构预置普通对话、普通额度、已接受记忆、手动人格、设置、冷却、主动事件和回执，迁移后逐表比对旧行。故障注入后仍为完整 v15。事务故障回滚授权与准入。用已安装 A21 的真实 Host 和当前桥接测试无绑定、拒绝模型新设置和保存本机短句，HTTP 与普通准入均为 0。`test_proactive_generation.py`、`old-core.json`。 |
| 幂等与额度 | 相同请求键只读回原结果，同键冲突被拒绝，原回执重放不改当前开关。重启沿原 grant 结算。淘汰 256 条展示事件后额度仍在。显式增加总额后仅新增差额可用。独立夹具先用完 1/1 主动额度，再使用 8/8 普通额度，主动重新核对增加至 2 后又产生一次主动 POST，普通用量仍为 8/8。见 `quota-split.json`。凭据换回原值须再核对。 |
| 实际模型结果 | 五个连续机会各结算一次，依次为 speak、silent、无效结构、121 码点和额度耗尽。前四个产生四条主动准入和四次 loopback POST，第五个均为零。普通准入为零。服务上限 48、128、512 实际发送分别为 48、128、128 tokens。`dsh-stable.json`、`low-release.json`、`high-release.json`。 |
| 实际数据核对 | 比对 Core 冻结摘要、实际接收的系统指令、序列化消息块和每个字段。四种普通路由分别交叉主动人格开关。原记忆纠正和遗忘后撤销旧提示，下一次只保留仍有效的手动偏好。跨角色和私人合成标记未进入正文。`matrix-release.jsonl`。 |
| 受控 transport | 16 项覆盖准确单次 POST、额外调用、地址、模型、输出上限、实际 key 与绑定、revision、工具、凭据来源、额外消息、输入、过期、撤权、attempt 及重定向。篡改用例 0 HTTP。307 只到原地址一次。`transport-stable.jsonl`。 |
| 竞争、故障与未知 | 23 个确定性交错覆盖 fetch 前、接受后首字前、半流、终态、绘制前和展示后。暂停、停用、勿扰、用户提交、归档、A20 重置、权限、切换、TTL、租约及凭据/路由变化分别结算。HTTP 401、503 与空闲流超时各用一次额度，未重试。真实 Core/Host 分别强杀后两条旧 attempt 保留 Unknown，旧 DSH PID 全部退出。双 surface 竞争仅原领取者取得展示回执。`matrix-release.jsonl`、`cold-release.json`。 |
| 用户优先与账本 | 用户提交在受控交错中及时返回，原主动生成停止后仅运行用户自己的普通回合。主动事件从未写入普通回合、近期问答、记忆提取、关系或人格成长。SQLite 队列触发器在用户提交落库时同步封住旧事件，补上应用内极短交互可能跨过两个 presence 心跳的窗口。 |

## 真实 AppKit 与持续可见

在签名验收包上从设置页明确启用模型模式。预检的主动事件 `2046c43713654ddcb11d1ecef8b0c502` 实际绘制「自然微笑」和气泡，赋图摘要 `a3609f2657e5cef44b25540b550aa1de11f09bda337d500141501c23ed583ee8`，Core 以相同 event_id 记录展示时间 `1796110241858`。气泡没有成为键盘窗口。「继续聊天」后由用户显式发送，普通回合 `F1CB4131-162D-40E0-B458-A55B756A4C87` 的原生赋图和 Core 回执使用同一命令 `2c22c84407001f69b4b6c960a5a8783027f6f818d80c6c2a1b9ad7ba79017cd4`。两条表现均走完 accepted → started → visual_committed → completed。见 `resident-release/preflight.json`。

正式段从 **2026-12-01T15:30:54.184050+08:00** 至 **2026-12-01T16:00:57.193580+08:00**，连续 **1802.989 秒**，共 **165** 个合格样本。测试 NSScreen 42、Renderer PID 944、桌宠窗口 78640、提示窗口 78661。每次同时核对 AppKit、当前 Space、WindowServer 可见几何和跟随读取。沿用 5 秒 Core tick、2 秒 presence、8 秒租约和 90 秒 TTL。仅在隔离 loopback Host 将调度间隔设为 20 秒。

- 预检及正式段合计四条主动准入、四次主动 POST，speak 两次、silent 两次。两次 speak 都有原生展示回执。普通用户显式聊天一条准入、一次 POST。正式计时开始前已发生首个主动问候和普通聊天，正式段新增三条主动准入。两次展示分别以「继续聊天」和「关闭」结算。其余 89 个机会中，模型选择静默 2 次，额度耗尽抑制 87 次。自采到第五个累计 POST 起连续 1747.0 秒、160 个样本保持 HTTP 数为 5。
- 调度累计 369 次，跟随读取从 162 增至 7370。主动 IPC 累计请求从 24 增至 866，主动 IPC 和跟随并发峰值均为 1。末次 trace 容量 256、丢弃 0、缓存图 4、表情图 8。末样本封存后退出，计时器为 0，气泡、临时图、回调和主动任务已清理。SDK 资源旁采 6560 个样本，记录 6 个 SDK 进程身份，全部退出。普通空闲 SDK 与主动 Session 的短时进程重叠已计入资源采样。Core 在普通推理开始前清理主动 Session。
- 下表为常驻进程采样的 P50 / P95 / 峰值。按最近旁采点将短命 SDK 合入后的全链路 CPU 为 3.90 / 5.90 / 87.90%，RSS 为 231.8 / 354.3 / 791.8 MiB。SDK 全部子进程按约 4 Hz 独立观测，同时最多 2 个，SDK 合计 CPU / RSS 采样峰值为 113.0% / 605.6 MiB。资源样本按实际进程计，RSS 合计可能包含共享内存。

| 进程 | CPU % | RSS MiB |
| --- | --- | --- |
| Bootstrap | 0.00 / 0.00 / 9.40 | 48.1 / 79.2 / 98.6 |
| Launcher | 0.20 / 0.30 / 0.30 | 22.5 / 24.5 / 35.8 |
| AppKit Renderer | 2.50 / 3.50 / 6.80 | 62.3 / 108.2 / 147.4 |
| WebContent | 0.00 / 0.00 / 0.30 | 8.0 / 23.1 / 28.5 |
| GPU | 0.00 / 0.00 / 0.10 | 10.1 / 16.9 / 20.5 |
| Network | 0.00 / 0.00 / 0.20 | 9.7 / 12.3 / 15.4 |
| Host | 0.40 / 0.80 / 0.90 | 16.4 / 17.9 / 18.2 |
| Core | 0.60 / 1.20 / 1.50 | 20.9 / 22.8 / 26.9 |
| 普通 DSH | 0.00 / 0.00 / 0.00 | 34.7 / 50.6 / 309.0 |

原始样本 SHA-256 `f29434b0226e1bf0874fdab7c6d05abc5a7a9a700968605f14f054bf8a52509d`。原件见 `~/.aetheria-a22/resident-release/` 的 `samples.jsonl`、`sdk-resources.jsonl`、`generation.json`、`ledger.json`、`measurement-sealed.json` 和 `exit-cleanup.json`。旧构建的准备段、显示器冲突、一次被全屏窗口遮挡和复核出站边界前的段落分别保存在自己的目录，未拼接计时。

## 投递、回归与交付身份

- 真实 AppKit 专项在生成完成、绘制前暂停时收到 0 次赋图。Stop 在半流时抑制旧事件，迟到内容未成气泡。丢弃展示回执后只读回原展示时间，手动接管撤下提示。强杀 Renderer 后替代进程以新 surface 启动，原四次额度仍为已用，0 次重复赋图。普通聊天在四个竞争点的实测受理时间为 1.13–1.90 毫秒。`regress/priority/summary.json`、`matrix-release.jsonl`。
- 正常签名候选包由 LaunchServices 启动，通过限定应用路径和 PID 的 AX 控件核对当前角色、模型及地址。先取消模型核对页，再实际勾选授权并启用。两个获准人格字段的值、场景和序列化资料逐字段匹配，Core 摘要与原生「查看原因」匹配。回原会话时保留未发送的合成草稿，用户另行输入、发送。42 个记忆、关系、人格及其他受保护表在主动过程前后逐行一致。候选包事件 `e2ce252b38c84309bd026341d8798432`。见 `regress/candidate/summary.json`。
- A21 本机短句、暂停恢复、丢回执与手动接管，A3/A4/A8 普通聊天、赋图、流式恢复，A14 文字路由，A13/A15 角色与会话，A20 重置，以及轻触与设置，均进行了串行原生回归。专项退出码在 `specialist-exits`。A7/A9 loopback、A12 来源纠正和遗忘、A20 六种 Core 路由、基线 iOS Core Bridge 的 77 项以及整合 #203 后的 95 项共享桥接检查另有日志（`ios-integrated.log`）。A17 实际安装点的合成 Keychain 恢复证据附在 Issue 的安装记录。
- 签名 QA、正常候选包及正式常驻源提交为 `9fbd6eaab98d9278f5c8121a78e4f603cad2c6f7`。此后 A22 增加验收夹具和记录，并整合 IOS-07 的主线 merge `07cbabdebc08585e6e87fb437d890dbffab7ac0f`，也纳入了 #211 的 macOS 外观验收资料。桌宠构建清单与原生代码的 Git blob 对照见 `build-equivalence.json`。合并前核对最终干净 head、本地四组退出码和审阅状态。合并后复核父提交、文件树、运行时全清单、服装和签名。最终 head、实际 merge、安装 CDHash 和恢复包身份分别见 [PR #210](https://github.com/lgw2023/U-AETHERIA/pull/210) 和 [Issue #209](https://github.com/lgw2023/U-AETHERIA/issues/209)。
- 全部推理发往本机合成接收方。新增真实 Provider 请求为 0。A7/A9/A12 保持 disabled，原用量为 2/2、3/3、3/3。未执行真实 Provider 试航、真实桌面观察、物理睡眠或系统权限变更。OD-009、OD-006、OD-031 继续开放，公共契约未冻结。
