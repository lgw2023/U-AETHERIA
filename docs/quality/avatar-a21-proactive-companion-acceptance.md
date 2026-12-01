# AVA-A21 本机主动陪伴验收

从最新主线 `6b5a85535797109af15d44765c9283f69f6cf93b` 建立独立工作树。交付范围是 M4 的 Mac 本机搭话实验。[Issue #204](https://github.com/lgw2023/U-AETHERIA/issues/204) · [操作说明](../ui-ux/user-flows/proactive.md#ava-a21-本机实验)

## 策略与持久边界

SQLite v15 增加按角色配置、按请求键查询的原操作和独立主动事件账本。设置按当前 Owner、角色、会话与权限/上下文代次核对。归档及撤销角色权限在同一数据库事务中停用设置、结算活动事件。会话归档和 A20 重置结算该会话的旧事件。渲染绑定更换时旧窗口投递身份失效。主动提示自身在会话正文、模型准入、记忆与关系等业务账本上的增量均为零。

Core 以 5 秒周期唤醒，当前绑定的原生 Renderer 每 2 秒声明显示资格，活动租约为 8 秒。Core 单实例每次最多评估一个到期机会，并原子分配全局唯一候选。日常实验频率是 1、3、6 小时。到期后推进一次 UTC 冷却，唤醒时超过 20 秒或缺少到期时的连续窗口租约则结算为错过。系统回拨保留原持久冷却，不重复消耗已处理的到期点。勿扰窗口按当前本机日历重新解释。开放事件的有效期为 90 秒，最近保留 256 条，配置原操作单独持久保存。

主动事件以 `event_id` 贯穿候选、独占领取、原生绘制和结算。普通聊天仍沿用 A4 的表现 `command_id`。主动提示沿用 accepted、started、visual_committed、completed 的呈现语义，必须同时通过非激活气泡文字和原生 PortraitView 实际绘制才提交展示回执。重复读取不重新领取事件。回执不明时查询原事件；Core 或 Renderer 重启会结算失效的窗口投递。手动接管和暂停动作优先于搭话。减少动态时使用静态微笑。

## 本机复现

用项目 Python 3.12 环境，在仓库根执行。验收 Host 使用 127.0.0.1 的合成 Provider。两条 AppKit 验收命令分别使用新的私有输出目录。正式常驻使用签名的 instrumentation 验收包，测试间隔由合成 Host 显式提供。

```sh
export PYTHONPATH=.:spikes/avatar
python3 -B -m unittest m0.tests.test_proactive -v
python3 -B spikes/avatar/pet/proactive_acceptance.py --dsh "$DSH" --output "$OUT/functional"
python3 -B spikes/avatar/pet/proactive_acceptance.py --app "$QA_APP" --dsh "$DSH" \
  --residency --interval 40 --output "$OUT/resident"
python3 scripts/local_checks.py
```

## 确定性矩阵与原生闭环

macOS 26.5.1 arm64、Python 3.12.13、Xcode 26.6。本地证据根为 `/Volumes/SSD1/.aetheria-a21` 与 `~/.aetheria-a21`。可控时钟 10 项通过。真实 Host 短测强杀 Core 后用同一事件读回原展示时间，并核对新 Core、正常退出重开的 Host 和新 Renderer 身份都保留原 UTC 冷却。新 Renderer 收不到旧窗口的提示。证据见 `host-restart-2.log`。

| 规则 | 观测 |
| --- | --- |
| 默认关闭、显式开启、有界冷却 | 缺少绑定时初始化零个事件。按角色授权，到期只领取一次。重复领取为空，冷却不重排。 |
| 勿扰、暂停、停用 | 跨午夜和时区切换在领取前重新核对。暂停/停用结算活动事件。原生窗口实际点击暂停、恢复与停用。 |
| 手动、Stop、用户回合 | 手动形象撤下原生提示，持续手动时到期结算 busy。暂停动作保留设置，用户生成时保持聊天表现。 |
| 睡眠、重启、时钟跳变 | 可控时钟跨越停机、回拨和前进，错过的到期点合并结算一次。原生睡眠通知来自测试夹具。 |
| 多客户端与丢回执 | 第二客户端不能领取；回执重读返回原 event_id。Renderer 查原账本恢复一次展示结果，单次赋图保持稳定。 |
| 生命周期、A20、权限 | 归档与恢复、切换、A20 代次和角色权限失效均挡住旧事件。权限缺失用禁止访问感知服务的夹具验证。 |

原生设置从菜单真实控件保存，首次使用确认，然后暂停、恢复并触发。事件 `de58f73976de4f81bcf6e77aa87010df` 实际绘制气泡和静态微笑，赋图摘要 `7074084e3eff678c77b7ed43e8b9145ee5aafcef106590bd06cffea893577887`，气泡未成为键盘窗口。Core 通过原 event_id 恢复展示时间 `1796095760394`，结算阶段为 `accepted → started → visual_committed → completed`。查看触发原因后点击继续聊天，原会话为空。用户显式发送一次，收到一条 loopback 响应。设置、调度和事件阶段模型准入与 Provider HTTP 均为 0。随后通过设置停用。见 `readonly-ack/native-loop.json`、`readonly-ack/dropped-receipt.json` 和 `native-priority/priority.json`。

## 连续可见常驻

签名验收包来源为 `31f821d25a05e33c1b9b09c810ff47cb080d5227`，夹具与复验提交为 `c4749080215f782aaf5781806ab6227d8789dd00`。该范围内的应用及运行时源文件逐项等同。使用 40 秒的隔离合成 Host 间隔，AppKit 正常时钟运行。测试显示器 ID 10、当前 Space 2138、2×，桌宠窗口 71436、气泡窗口 71464、Renderer PID 14164。预检事件 `4fd092cd19b74e668dbf5faf60557f65` 通过 WindowServer 无遮挡、短句实际绘制、赋图、同事件 Core 回执和用户关闭。正式连续样本从 **2026-12-01 10:58:34.911586 +0800** 到 **2026-12-01 11:28:37.107515 +0800**，净长 **1802.155 秒**，共 **162** 个样本。末次样本封存后退出。样本 SHA-256 为 `7ae55b1bdb0e5c635a75487c76c6efa51dc8edab0bda01577a73e41fe7b80a7a`。

- 跟随读取 350 → 7556，峰值在途 1。Core 调度 17 → 378，正式区间新增 41 次触发。实验链路内一次只有一个主动陪伴请求在执行。
- 含预检共 45 条主动事件。获得实际展示回执 43 条，用户关闭 42 条，超时 1 条、抑制 2 条（missed 1, paused 1）。事件 ID 与原生赋图逐项去重。
- 图像缓存峰值 1 张、表情缓存 8 张。原生 trace 容量 256，丢弃 0。Renderer 热状态计数 {0: 755}，枚举 0 为正常。
- 真实 Provider 请求、本机 Provider HTTP 和模型准入增量均为 0。9 个所属进程退出，计时器 0，表达临时图和气泡清理完成。证据见 `resident-6/preflight.json`、`samples.jsonl`、`ledger.json`、`measurement-sealed.json` 与 `exit-cleanup.json`。

| 进程 | PID | CPU 中位 / P95（%） | RSS 中位 / P95（MiB） |
| --- | ---: | ---: | ---: |
| launcher | 14155 | 0.10 / 0.30 | 19.58 / 20.66 |
| renderer | 14164 | 2.20 / 3.80 | 37.04 / 42.61 |
| web | 14167 | 0.00 / 0.10 | 6.88 / 9.62 |
| gpu | 14165 | 0.00 / 0.00 | 7.19 / 9.14 |
| network | 14166 | 0.00 / 0.00 | 7.17 / 8.02 |
| host | 14145 | 0.30 / 0.70 | 13.25 / 13.78 |
| core | 14146 | 0.10 / 0.40 | 14.61 / 14.86 |
| dsh | 14147 | 0.00 / 0.00 | 4.23 / 7.33 |
| bootstrap | 14153 | 0.00 / 0.20 | 20.87 / 26.48 |

逐次相加后，全链路 CPU 中位 2.80%、峰值 22.20%，RSS 中位 131.22 MiB、峰值 283.62 MiB。相加的 RSS 含共享页。该段同时有串行短测在主屏运行，表内为已识别的本链路进程。

主屏预检发现 macOS 程序坞 layer 20 覆盖整屏。首次签名启动等待外置卷依赖校验超时，换用日常应用已固定的用户目录运行时和原件。早期准备段、整合主线前的退出、测试显示器交接失效以及暂停动作造成跟随读取停顿的段均留在独立目录。虚拟测试显示器正式证据独立成段。系统真实入睡、手动系统授权和物理副屏未在 A21 重新执行。

## 现有能力回归和交付

| 专项 | 退出码 | 证据 |
| --- | ---: | --- |
| A1–A4 表现与阶段回执 | 0 | `regress-a4.log` |
| A3 快捷聊天与取消 | 0 | `regress-a3.log` |
| A20 旧流、草稿和重置恢复 | 0 | `regress-a20.log` |
| A14 服务设置 | 0 | `regress-a14.log` |
| A18 长历史阅读 | 0 | `regress-a18.log` |
| A19 历史搜索 | 0 | `regress-a19.log` |
| 已合入轻触 | 0 | `regress-touch-verified.log` |
| 已合入桌宠设置 | 0 | `regress-settings-verified.log` |
| A13 角色生命周期与在途保护 | 0 | `regress-a13.log` |
| A15 会话生命周期 | 0 | `regress-a15.log` |
| A5 原生记忆审核 | 0 | `regress-a5.log` |

轻触与设置的首次运行选错了基础装种子，启动窗口前即识别为样本类型不匹配。复验使用已确认的工作装 W01 种子。另跑 A20 六种 Core 路由与 iOS Core Bridge 77 项。沿用 A20 干净工作树 `8525da99de0777f5ad9f39fef0c393f2408ed9b6` 的记忆、人格、关系及角色/会话管理证据，运行库、Swift 外部 Core 桥接合同及原生主体入口按相关路径比较。A5–A12 及 A13/A15 的 30 个运行库、原生控件或测试夹具文件 blob 与 A20 一致，原构建和证据归属见 A20 的 `evidence-index.json`。A21 改动的宿主分发、Core SQLite、跟随与原生表现已补验。证据比对见 `reused-source-equivalence.json`。试航配置 A7 2/2、A9 3/3、A12 3/3 均为 disabled。

最终干净 head、本地四组门禁、按 SHA 合并与从实际安装点恢复验收的对应记录见 [PR #207](https://github.com/lgw2023/U-AETHERIA/pull/207)。安装结果与关闭时间见 [Issue #204](https://github.com/lgw2023/U-AETHERIA/issues/204)。
