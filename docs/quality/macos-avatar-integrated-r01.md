# macOS 桌宠外观与交互阶段集成验收 R01

[Issue #208](https://github.com/lgw2023/U-AETHERIA/issues/208) · [机器可读记录](macos-avatar-integrated-r01.json) · [普通应用操作](../../spikes/avatar/pet/README.md#默认-deepseek-外观管理)

**本机 macOS 阶段验收通过。** 默认 DeepSeek、栖光基础装 E02 和工作装 W01 已用同一普通签名构建验证。 新增原画 0，真实外部 Provider 请求 0。本轮仓库改动为阶段验收与操作文档。

## 起点与普通构建

交接基线为 `e6b22c606530b7b9f9978311476d401a32c576da`，与 #206 受测 `abda775805158d629113d16c0bc5810aa0d74200` 共用 tree `e66631922cf436fcd00bcd4cd96b11dcac545f92`。刷新后从已包含 [A21 #207](https://github.com/lgw2023/U-AETHERIA/pull/207) 的 `c01f7001194bcd941599c4b638164119ba17119c` 构建，tree `420ba8868428e5e1ce86c047971d326781aa6969`。应用为 ad hoc 普通签名，CDHash `60cdc42b4debabe47addc5b87863153ffef3d634`，Renderer SHA-256 `f698df1b5876be11311250e452b5c525d98eec77e19b4ec1f2d19445ac6db466`。平台为 macOS 26.5.1（25F80）、arm64、Python 3.12.13、Xcode 26.6。

验收期间 iOS-07 合入 `07cbabdebc08585e6e87fb437d890dbffab7ac0f`。该差异只涉及 iOS 客户端、iOS Bridge、测试和相关文档。最终门禁前逐项核对 macOS 运行时和原生构建输入，保留普通应用的原构建身份。 [PR #203](https://github.com/lgw2023/U-AETHERIA/pull/203)

使用独立应用、全新合成角色及短路径隔离 UI/Core。测试屏为 WindowServer 虚拟 2×。三份既有 ZIP 逐件核验后复制到文件选择器的输入目录。正常退出后移走该目录，重开沿用已经安装的原件。构建清单的外部路径在整个验收期间不可用。签名与应用内文件按 SHA-256、inode、大小和 mtime 比较。

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| 八模型精选原包 | 48,224,120 | `5a53e35324a8e2c42680bbffaaaf31c788cd22622e0f20bffb69e0188fb0c266` |
| 基础装 C03 完整样本 | 41,587,773 | `a5166a1037878841e33c11b7af7ffc8b62980f07ced70d29d740d3b31019820d` |
| 完整工作装样本 | 16,776,709 | `3eb9bc27ddee6cfeaacce7a3fbe8668d24afe730f4c7c49a29fea30587e37ade` |

DeepSeek 选择器从 ZIP 安装 24 件登记原件、原始索引及本机安装记录。三份资源的安装先于角色绑定和衣装应用。

## 能力矩阵

合并版本和历史原报告均保留原执行范围。配对 JSON 收录完整的 PR head、合并 SHA、合并时间及对应源码入口。

| 能力 | 合并版本 | 历史证据 | R01 抽验 |
|---|---|---|---|
| 栖光静态衣装绑定与重开 | [#153](https://github.com/lgw2023/U-AETHERIA/pull/153) `442c1b35` | [原报告](qiguang-local-binding-r01.md) | 同角色 E02、W01 及默认的确认与往返 |
| 工作装十四相位一轮，2820 ms | [#155](https://github.com/lgw2023/U-AETHERIA/pull/155) `ef26d205` | [原报告](qiguang-pet-work-motion-r01.md) | 14 相位录像及末段驻留专项 |
| 基础装三十二相位一轮，8360 ms | [#157](https://github.com/lgw2023/U-AETHERIA/pull/157) `ee0b9713` | [原报告](qiguang-pet-base-motion-r01.md) | 32 相位录像、播放期间调宽与锁定 |
| 基础装全身八表情 | [#159](https://github.com/lgw2023/U-AETHERIA/pull/159) `a47480b6` | [原报告](qiguang-pet-base-expressions-r01.md) | E02、认真、轻触用自然微笑 |
| 基础装按绑定会话静态跟随 | [#161](https://github.com/lgw2023/U-AETHERIA/pull/161) `f8ef0b97` | [原报告](qiguang-pet-state-follow-r01.md) | E07 思考、E02 回落和同命令回执 |
| 原生外观管理与当前使用 | [#163](https://github.com/lgw2023/U-AETHERIA/pull/163) `6b6b1094` | [原报告](qiguang-appearance-manager-r01.md) | 三卡、操作与当前使用 |
| 返回默认 DeepSeek 的首帧与持久绑定 | [#167](https://github.com/lgw2023/U-AETHERIA/pull/167) `53d72a27` | [原报告](qiguang-default-return-r01.md) | W01 返回 DeepSeek 的可见首帧及 Core 确认 |
| 栖光静态、表情及动作整套安装 | [#170](https://github.com/lgw2023/U-AETHERIA/pull/170) `8a9f0acc` | [原报告](qiguang-outfit-import-r01.md) | 连续安装三包，应用前资产可用 |
| 管理窗独立舞台及播放器 | [#173](https://github.com/lgw2023/U-AETHERIA/pull/173) `9e20f61c` | [原报告](qiguang-appearance-preview-r01.md) | 独立管理窗播放时桌宠轻触并恢复 |
| 工作装自然微笑与认真原画 | [#179](https://github.com/lgw2023/U-AETHERIA/pull/179) `d551d890` | [原报告](qiguang-work-expressions-c03-r01-2026-11-30.md) | 历史原画已由 #182 接入 |
| 工作装三表情和四阶段会话跟随 | [#182](https://github.com/lgw2023/U-AETHERIA/pull/182) `a5fcb23e` | [原报告](qiguang-pet-work-expressions-r01.md) | W01、E07、E01 及回合跟随 |
| 默认 DeepSeek 管理、半身表情及独立预览 | [#187](https://github.com/lgw2023/U-AETHERIA/pull/187) `71839728` | [原报告](deepseek-appearance-manager-r01.md) | 全身待机、认真、休闲和独立预览 |
| 三卡的资源详情、只读检查及缓存 | [#190](https://github.com/lgw2023/U-AETHERIA/pull/190) `57d55f68` | [原报告](appearance-resource-diagnostics-r01.md) | 健康检查、三件故障抽验与修复 |
| 从常规原生选择器直接导入栖光 ZIP | [#194](https://github.com/lgw2023/U-AETHERIA/pull/194) `0d311587` | [原报告](qiguang-sample-zip-r01.md) | 真实 AppKit 文件面板导入两套栖光 ZIP |
| 三形象静态轻触回应并恢复 | [#199](https://github.com/lgw2023/U-AETHERIA/pull/199) `5b431e10` | [原报告](native-pet-touch-r01.md) | 三套形象轻触回应约 1000 ms 并回原姿态 |
| 原生位置、宽度、置顶、穿透和减少动态 | [#201](https://github.com/lgw2023/U-AETHERIA/pull/201) `159155cc` | [原报告](native-pet-settings-r01.md) | 设置窗、锁定、尺寸、置顶、穿透与减少动态 |
| 默认 DeepSeek 私有安装与修复 | [#206](https://github.com/lgw2023/U-AETHERIA/pull/206) `e6b22c60` | [原报告](deepseek-private-install-r01.md) | 私有原件白名单、重开、校验及签名一致 |
| A21 本机主动陪伴，独立交付 | [#207](https://github.com/lgw2023/U-AETHERIA/pull/207) `c01f7001` | [原报告](avatar-a21-proactive-companion-acceptance.md) | 基线保留，独立交付 |

| 当前证据层级 | 能力与边界 |
|---|---|
| 普通签名应用实测 | 默认 DeepSeek、栖光 E02/W01 的私有安装、重开及三形象可见首帧。独立预览、动作、轻触、设置与会话回执 |
| 专项探针计数 | 两个书本动作的尾段时钟、Renderer 内部读解码赋图、计时器、队列与清理 |
| 原画已验，正式入口尚未采用 | 基础装半身八表情、S04 左侧和 B02 背面已过原画或独立样本审阅，正式桌宠 Profile 仍未接入。工作装独立原画中间姿势已有网页或样本验收，正式桌宠只提供现行整段动作 |
| 尚未实现 | 栖光四向行走和工作装半身、其余表情。正式 Live2D 分层及变形。跨设备衣装与交互 |
| 平台或发行资格待独立验证 | 物理 Retina、多屏、iPhone、逐件公开发行授权 |

历史独立常驻保留其实际时钟和构建。

| 形象 | 上海时间起止 | 秒 | 原构建 |
|---|---|---:|---|
| DeepSeek | 2026-11-25T09:37:18.838+08:00 至 2026-11-25T10:16:03.839+08:00 | 2325.037 | [4e7e2e63](avatar-a2-native-acceptance.md) PET_INSTRUMENTATION |
| 栖光基础装 | 2026-11-30T07:53:30.867+08:00 至 2026-11-30T08:23:32.716+08:00 | 1801.826 | [6a3c4fd4](qiguang-pet-state-follow-r01.md) PET_INSTRUMENTATION |
| 栖光工作装 | 2026-11-30T17:00:52.991+08:00 至 2026-11-30T17:30:54.816+08:00 | 1801.829 | [7feff753](qiguang-pet-work-expressions-r01.md) PET_INSTRUMENTATION |


## 普通操作、时序与修复

普通截图和录像取自 `ordinary-08/`，连续观测另见下节。绑定后同一角色及会话随默认 → E02 → W01 → 默认往返。三次换装都由真实桌宠绘制首帧和 Core 同票据确认。后来执行的三种形象会话跟随保留同一绑定。受控 Provider 只监听 loopback。每次对话保留来源、命令、实际画面与 Core 的 accepted、started、visual_committed、completed。三种形象的思考和回落画面与登记源或同窗手选参考逐项比较，摘要见普通应用批次的 `follow-pixel-match.json`。

| 表现 | 普通应用录像比对 |
|---|---|
| DeepSeek 休闲吃饭 | 4 相位，按登记像素路线匹配。四画面实测约 367 / 368 / 353 / 3445 ms，之后恢复待机 |
| 基础装取书、阅读、放书 | 32 相位，按登记像素路线匹配。末相位与稳定静态使用同一原图，驻留由专项计时分辨。补充录像归 ordinary-06 |
| 工作装合书至空手 | 14 相位，按登记像素路线匹配。末相位与稳定静态使用同一原图，驻留由专项计时分辨 |

同源码专项按 AppKit 赋图单调时钟取得基础装 8366.3 ms、工作装 2830.0 ms，末段分别驻留 302.8 和 365.4 ms。专项在播放中调宽并切换位置锁定，动作 generation 延续。

- 手动接管、恢复自动、快捷聊天新回合和 A20 上下文重置。通过，见 `short-01/`。
- 健康重导文件身份与画面保持、DeepSeek 索引缺失、基础装表情包缺失、工作装静态依赖损坏与修复。通过，见 `short-03/`。
- 实际点击、右键、穿透命中、拖动及衣装和偏好重开恢复。通过，见 `short-03/`。

故障短测中，DeepSeek 索引缺失、基础装表情包缺失、工作装静态 PNG 摘要错误分别定位到对应路径。工作装的表情和动作同时报告静态依赖失效。用各自原 ZIP 修复后读回预期摘要，Core 成功衣装记录与聊天请求计数保持。

工作装锁定时轻触与右键有效，穿透点击由测试自有下层窗口接收。解除锁定后实拖 12 pt。关窗重开恢复 W01、位置、216 × 288 pt、锁定、置顶和减少动态。

准备批次保留在证据目录。验收工具修正了模块同名、启动锁等待、按桌宠标题定位改宽后的窗口和诊断 JSON 边界。虚拟显示器的输入错位及重叠窗口均保留原记录。正式常驻使用前述应用和已通过安装的隔离资产副本，单独新建角色与会话。应用级截图与动作录像在普通短测采集。探针初测基础装单轮为 8662.7 ms，保留逐相位间隔及末段驻留供复核。

## 连续可见常驻

正式观测使用 `ordinary-15/`。上海时间 2026-12-01T15:15:04.388555+08:00 至 2026-12-01T15:45:05.907555+08:00，净长 **1801.538 秒**。Renderer PID **91496**，窗口 **78208**。记录 2103 次窗口探测和 195 次资源采样，AppKit 可见性中断 0 次。

WindowServer 几何探测记录 1 次外部矩形交叠候选。限定在测试虚拟屏的桌宠裁片与同一窗口前景完成 6863 次像素比较。稳定段 6610 次，前景像素通道绝对差中位 1.49。合成观察器随试验退出。几何、像素与判定原样保存在 `ordinary-15/visibility-signal-verification.json`。

最后一次显式切换与会话完成后，稳定区间 1736.5 秒。跟随读取 82 → 7024，回执 60 → 60，验证 8 → 8。纯外观交互期间没有额外聊天。

稳定段读取持续更新命令有效期，命令标识种类 1。重复命令沿用原有呈现并直接返回。详见 `core-wire.jsonl`。

| 进程 | PID | CPU 中位 / P95 / 峰值（%） | RSS 中位 / P95 / 峰值（MiB） |
|---|---:|---:|---:|
| host | 91463 | 0.30 / 0.50 / 0.80 | 14.19 / 15.52 / 16.08 |
| core | 91464 | 0.30 / 0.60 / 1.10 | 16.78 / 18.41 / 23.42 |
| dsh 1 | 91465 | 0.00 / 0.00 / 0.00 | 10.81 / 10.81 / 10.81 |
| dsh 2 | 91913 | 1.70 / 1.70 / 1.70 | 259.95 / 259.95 / 259.95 |
| dsh 3 | 92187 | 8.50 / 8.50 / 8.50 | 316.30 / 316.30 / 316.30 |
| dsh 4 | 92340 | 12.90 / 12.90 / 12.90 | 314.55 / 314.55 / 314.55 |
| dsh 5 | 92394 | 0.00 / 0.00 / 4.60 | 6.38 / 49.58 / 313.95 |
| bootstrap | 91469 | 0.00 / 0.00 / 6.10 | 25.05 / 34.22 / 85.62 |
| renderer | 91496 | 1.20 / 2.20 / 8.10 | 32.38 / 52.03 / 137.70 |
| launcher | 91480 | 0.10 / 0.10 / 0.40 | 20.20 / 21.80 / 62.48 |

独立短测的不透明面板完全覆盖角色时，AppKit 停止读取并退休旧呈现。移开面板后从新代次恢复。此前外部应用叠窗导致结束的观察段完整保留。

独立隐藏短测中，原窗口离屏、旧呈现退休。恢复交互后同一窗口重现，当前会话按新代次恢复。保存偏好的短测另行退出并重开应用。

DSH 在四个显式回合后按既有会话模型自然轮转。稳定区间状态显示 DSH 异常重启 0，Core 异常重启 0。

正常退出保存原生与启动器回执，确认 10 个所属 PID 全部结束。

普通包采集 Core 可见的读取和回执、轻触计时器回执及进程资源。Renderer 读图、解码、赋图、缓存、在途、队列、动作及预览播放器的内部计数使用同源 instrumentation 短测。两轮各自保留构建与进程身份。

短测稳定段表情读取 0 → 0、解码 0 → 0、赋图 2 → 2。跟随峰值在途 1，采样回执队列 0。预览播放器、诊断任务和动作计时器在稳定段为 0，缩略图缓存稳定为 3。退出时计时器、在途和回执队列均为 0。

## 主动陪伴接续规则

- 当前显式衣装和窗口所持租期决定可用图源。实际可见首帧经 Core 确认后提交衣装。管理窗预览与资源安装各自持有操作身份，已确认的桌宠呈现保持。
- 手选、显式播放和换装可接管。选择「恢复自动表现」后依据当前会话重新投影，回执按现行命令、作用域、代次和挂载窗口核对。A20 重置使旧会话上下文的呈现退出。
- 轻触为临时静态微笑，要求当前位图和窗口作用域匹配；自动模式要求 idle 可见绘制已完成。手动、动作、窗口失效、聊天占用和新的会话投影分别触发既有暂停或退休。
- A21 属于单独授权的本机实验。它以独立事件 ID 和显示租约协作，尊重用户回合、手动接管、暂停和活跃轻触。主动提示自身不通过聊天发送入口。 [A21 专项](avatar-a21-proactive-companion-acceptance.md)

## 交付证据与独立事项

本机证据根 `/Volumes/SSD1/u-aetheria-evidence/macos-avatar-integrated-r01/`。普通应用在 `app/U-AETHERIA.app`。安装、签名和截图在 `ordinary-08/`，正式观测的资源与窗口序列在 `ordinary-15/samples.jsonl` 和 `ordinary-15/visibility.jsonl`。历史 PR 核对在 `history-prs.jsonl`，失败批次及专项见配对 JSON。最终干净提交的四组本地门禁、远端 head 和合并树核对归 `gates/summary.json`、`delivery.json` 与 R01 PR。

剩余专项包括物理 Retina 2× 与物理多屏验收、iPhone 外观换装和触摸交互、栖光半身与视图进入正式 Profile，后续原画、表情、动作和视角、正式 Live2D 分层、建模及变形、可公开发行的逐件资源授权、A21 本机实验的后续主动陪伴与高级语义表现策略。日用应用由主线发布流程安装。
