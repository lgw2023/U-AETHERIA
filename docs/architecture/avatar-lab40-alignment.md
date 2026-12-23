# Lab40 合入计划与空闲成本记录

2026-12-18，macOS 26.5.1 arm64。Lab40 已获批准作为 R 系列交互基线。此次只记录预演、实测、历史线冻结和接口提案。主干运行时与默认桌宠保持原样。

## 合并边界

远端 [main](https://github.com/lgw2023/U-AETHERIA/commit/74b117ee7f4fcae53e247b5e2904b3507bbaf8ce) 与指定目标一致。[Lab40](https://github.com/lgw2023/U-AETHERIA/commit/56f5f0ffc43419d037cc5ce4b1e86264e6c16112) 和主干从 `29c11491` 分开，两侧分别独有 22 和 241 个提交。以主干为第一参数执行 `git merge-tree --write-tree`，返回 0，结果树为 `a04df32d73059e0c17268b48150791aa582554ce`。相对主干只新增 `spikes/avatar-studio/` 下 79 个文件，7,458 行。子树与 Lab40 逐对象相同。将预演树的 Studio 目录导出后运行 `node --test tests/*.test.mjs`，Node 26.3.0，83/83 通过。

1. 对齐后从当时的远端主干建集成分支，保留 Lab40 全部提交和原分支。重新核对预演和目录边界，仅带入 Studio 源码、测试和说明。主干前移时重新生成树并复验。主干和实验室的旧验收仅作对照。
2. 在干净的最终 PR head 上跑 `python3 scripts/local_checks.py`、Studio 五组、公开目录 JS 与校准测试。复核 Metal 和 SwiftShader 各 60 组 21,660 帧、接管恢复、遮挡与故障拒绝。保留原始 FaceJaw F030 的预期退出 2、宽体拒绝和闭眼隔离。PR 按 [本地验收流程](../delivery/ci-cd.md) 记录 head、平台、各组退出码、证据索引、未覆盖项和审查结果。未通过则阻止合并。
3. A → R 接线另提变更，先在隔离窗口内按开关切换并复用现有渲染表面。相同角色与素材下依次测主干、已接线但静止、微动和交互恢复。分列装载与稳态，核对所有关联 PID、后台暂停、唤醒首帧、停用和崩溃回退。资源和回执未验收前保留原桌宠默认路径。无需 Lab41 调曲线。

## 真实窗口测量

**降帧有效，主干资源预算仍待接线验证。** 独立预览在固定站姿下降低了 89.6% 的窗口收帧频率。两次预览的平均 CPU 相差 29.16 个百分点，开启后下降 74.1%。启用降帧后，预览进程组的 CPU 与采样峰值 RSS 仍明显高于主干静态窗口。两条路径的素材、执行栈和进程构成不同，不能把差值视为合入增量。

| 测量对象 | 本机时间 UTC+8 | 单调秒数 | 平均 CPU | 采样峰值 RSS MiB | 重绘次数 / Hz |
| --- | --- | ---: | ---: | ---: | ---: |
| 主干 · 原四进程 | 14:49:57.512–14:52:57.521 | 180.020 | 1.11% | 240.3 | 0 / 0.00 |
| 主干复测 · 含 WebKit 七进程 | 14:58:26.097–15:01:30.993 | 184.994 | 0.88% | 241.5 | 0 / 0.00 |
| Studio · PoseCadence 开 | 14:50:29.573–14:53:29.563 | 180.000 | 10.20% | 925.4 | 1,122 / 6.23 |
| Studio · 每次刷新均绘制 | 14:58:12.227–15:01:12.130 | 180.000 | 39.35% | 1204.1 | 10,800 / 60.00 |

- 主干使用 5/5 开发配置、合成角色与本机回环服务。每轮原生邀请展示回执一次，关闭并停用后续邀请，再观察真实窗口。原口径为 Host、Core、AppKit 和 Python 驱动。复测加上该 WebView 的 WebContent、GPU 和 Networking。每次检查窗口可见且未遮挡。计数取测试副本 PortraitView 屏幕 drawRect 增量，初始帧不计，静态合成肖像未启用常驻眨眼。零次只代表该视图。
- Studio 两轮均用同一离线 C03 包、486×500 pt AppKit 窗口和独立的三个 WebKit 服务，加预览本体共四个 PID。隔离副本关闭观察脚本的合成交互，延后自主动作，保留呼吸、重心和实际绘制。对照只将静立降帧判断替换为每次刷新放行。两轮各连续观察约 182 秒，取预热 3 秒后约 180 秒。按原生窗口通过校验的帧计数，画布提交增量分别为 1,122 与 10,800。未测显示器物理刷新。
- 主干两轮独立采样，七进程复测中四个原进程合计平均 CPU 也为 0.88%，三个 WebKit 服务在 ps 精度下均为 0.0%。每 5 秒用 ps 汇总进程 CPU 和 RSS，CPU 按样本平均，100% 约一核。RSS 按同一时刻合计取峰值，可能重复计共享页。降帧组峰值出现在首个样本，RSS 中位数 215.9 MiB，30 秒后峰值 464.0 MiB。单看预览本体平均 CPU 2.00% 会漏掉辅助进程开销。两组宿主与各自预览部分时段并行，属于单机单轮对照。全部测试进程和关联服务退出，无残留。未测整机瓦数。
- Lab40 的 `stage.mjs` 预览使用 PoseCadence，`live-stage.mjs` 互动工具使用 LiveAttention 与 LiveRenderer，主干使用原有肖像路径。三者尚未串联。历史互动页 60 Hz 和本次静立数字分别保留。完整记录按 SSD1 本机索引 `R40-align.2o5bZ4mZ` 查阅。

## 历史分支处置

| 来源 | 决定和最小提取范围 |
| --- | --- |
| `lgw/avatar-r37-host@4cf67e03`、`lgw/avatar-pt01-host@ecfcc3bc` | 自本记录起冻结，保留历史和原件。两支各落后 243 个提交，各独有 12、14 个提交。两次预演都在 `aetheria_m0/core.py` 冲突。旧 mock 选项直接替换为 OfflineDialogue，绕过主干 ModelGateway。禁止整支合入。未来有本地语音需求时只审取两支内容相同的 `local_speech.py` 与 `offline_timing.py`，补取消、超时、时钟和无语音降级测试。 |
| 独立 Studio r37 `7a1ad0a` | 评审 Recipe v1 schema、画布与来源摘要、图层绑定和宽体/高身合成夹具。保留来源与许可。其 `web/pose-runtime.mjs` 与 Lab40 的 SHA-256 相同，沿用现有 PoseEvaluator，补契约测试即可。 |
| feiyu-studio-r01 `ca3699a` | `web/shared-motion.mjs` 也与 Lab40 逐字节一致。只补 profile 与 Recipe 摘要绑定、方向、两侧已检范围和缺项回中测试。歪头、呼吸、注视用 −1 至 1，眨眼用 0 至 1。保留单侧、歧义、静态和多体型回归。 |
| pt01-studio `ff8382e` | 等音频接入再提取 `MetalOutput.inc` 的帧有效性判断。解码前及提交前核对 session、windowId、epoch、generation、单调 sequence、deadline 和表面身份。失效时退休，按 drawable ID 关联呈现回调。区分编码、提交、GPU 完成与实际呈现。 |
| 研究适配器 | `adapters/loco/` 原地归档用于回归。按原许可记录将 `adapters/langcore/` 和 AGPL-3.0-only 探针保留在本地研究环境，主仓不复制、不导入、不打包。上述独立 Studio 仓库均无 origin，不整仓迁移。 |

## A → R 最小接口草案

A 负责授权、语义、优先级和回执。沿用 [presentation.py](../../aetheria_m0/presentation.py) 的命令信封，在宿主侧核对当前角色、衣装、core_epoch、presentation_generation、command_id 与 expires_at。R 只接收对应有效期内的表现快照。以下三个字段为提案，默认空闲、无风格、无邀请。

| 字段 | 来源和表现 |
| --- | --- |
| `style` | 从 [local_emotion_style](../../aetheria_m0/cognitive.py) 取经授权且有效的 CURRENT_EMOTION_STYLE，仅投影 state 和 intensity。engaged/moderate 轻微增强注视，settled/moderate 弱化重心移动，fading/low 回中。其余组合、过期和撤权都清空。禁传原因、记忆、文本和模型参数。 |
| `phase` | speaking 随流式说话进入轻微节律，缺少音素时不做口型同步。attentive 映射 listening，安静回应保持倾听。thinking 保守沿用倾听姿态，idle 回到基础呼吸。取消、停用、不可用时清空临时动作。 |
| `invite` | 由 [ProactiveCompanion](../../spikes/avatar/pet/ProactiveCompanion.mm) 确认 displayed 后，按 event_id 去重，只转发一次不含正文的提示脉冲。展示失败或被抑制时不触发。关闭、过期、切换与打断时撤销。R 不签发邀请回执。 |

在 `LiveAttention.sample` 的基础姿态入口混合信号，保留真实指针事件及其接管、恢复规则。停止与失效优先，其次是直接交互、对话、邀请、空闲。只在正面静立时按最后成功提交姿态降帧。先把 head、gaze、breath 等转换到可比较的姿态字段，不能将 LiveAttention 的输出直接传给需要 gx、gy、tilt、lean 的 PoseCadence。切态、交互、恢复与首帧立即求值。经已检映射、PoseEvaluator、MotionSafety 和眼部检查后才由 LiveRenderer 发布，失败保持最后安全帧并回退。用乱序、重复、换角色、静默、撤权和缺绑定用例验证，保持原有视觉回执顺序。

## C03 解耦顺序

1. 在 `web/avatar.mjs` 拆开通用包校验与 C03 适配器校验。保留体积、摘要、内嵌 PNG、版本及绑定检查。将 c03-stage-v1、30 fps、视角和帧数要求放回旧适配器。未知适配器拒绝加载。
2. 由画布元数据统一正反坐标变换，覆盖 `web/stage.mjs`、`adapters/preview/PetWindow.m` 及探针 `adapters/preview/live.js` 中的 1020×776、扫描行和锚点。验证缩放、透明边界、拖放及两种非 C03 尺寸。
3. 在 `web/actors/mouth.mjs` 将 80×40、列界、行跨度、插值边界与掩码长度绑定到口型图元数据。先保留原尺寸逐像素回归，再测异尺寸、越界与缺图。未绑定时关闭口型，保留其他表情。
