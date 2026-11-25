# 宠物外观进度与原生回归补强

**日期：** 2026-11-25（Asia/Shanghai）  
**当前整合基线：** `92e4f370426b6d0935b9b5cdd2b942ec5e1f2e44`（PR #57）  
**状态：** DeepSeek 原画视觉与完整常驻已在主线完成；本轮合成图库、手动播放循环及 CI 已通过与 PR #57 的整合回归，数值与原画证据分别归档。

## 1. 最新主线实际进度

合并前核对发现 [PR #57](https://github.com/lgw2023/U-AETHERIA/pull/57) 已完成真实 Mac 的 A2 验收。本轮整合完整保留这些成果。新项目约定以 **连续 1800 秒**作为完整常驻时长；两小时不再作为门槛。

| 工作线 | 当前结果 | 依据 |
|---|---|---|
| DeepSeek 原画窗口审阅 | 待机、吃饭、四向行走、工作/等待、八表情和自动/手动切换已逐项审阅；实际 1× 窗口与 2× 离屏图 | [A2 原生验收](avatar-a2-native-acceptance.md) |
| 原画问题修复 | 背向并腿帧下移 20 个源像素；镜像保留源 RGB profile；DeepSeek 表情 crop 改为 `[16,82,468,552]` | 同一 A2 报告的修复前后对照 |
| 绑定会话完整常驻 | 实测 **2325.037 秒（38 分 45 秒）**；76 组样本；Renderer 正常退出，关联进程残留 0 | [A2 数值摘要](avatar-a2-native-residency.json) |
| 栖光 P1 | 正式女性参考与规格已有；女性母版、正式八表情、跨形态素材和建模仍待制作 | [交付计划](../art-direction/delivery-plan.md) |
| 其他模型扩展 | 保留现有资源，新增设计与动作补齐暂缓 | [DeepSeek 主线计划](../art-direction/deepseek-primary-asset-plan.md) |

A2 真实包运行绑定 `4e7e2e638b23e14dbb7de94e87f2a51a087f6852`，环境 macOS 26.5.1 / arm64、Xcode 26.6。三次完整吃饭分别在 4513.874 / 4514.334 / 4514.061 ms 回待机；Core 42 张受保护表全行一致。常驻 Renderer CPU 中位 1.25%、P95 3.00%，RSS 中位 43.46 MiB、采样峰值 65.27 MiB；完整测量方法与清理过程以 A2 报告为准。物理 2× 显示器与 iPhone 仍是单独的未实测项，不阻挡日常迭代。

## 2. 本轮补入的独立能力

保留主线 `workshop_visual.py` 的逐次赋图/绑定会话审阅和 `workshop_residency.py` 的完整绑定会话常驻入口。本轮两个独立工具改名，避免覆盖这两条路径。

| 入口 | 用途 | 结果与范围 |
|---|---|---|
| [`workshop_visual_gallery.py`](../../spikes/avatar/pet/workshop_visual_gallery.py) | 经共用 PortraitView 和实际 WorkshopPlayer 生成离线审阅册 | 41 场景、164 张 PNG；浅/深背景 × 1×/2× 离屏密度；逐项备注和 JSON 导出 |
| [`workshop_playback_residency.py`](../../spikes/avatar/pet/workshop_playback_residency.py) | 独立手动动作循环，使用隔离 Host/Core | 默认 1800 秒；完整动作、静态保持、打断、隐藏恢复、减少动态和暂停；不冒充绑定会话验收 |

图库完整透传主线 `expression_crop` 和 `frame_drop_fraction`，由同一播放器执行裁切、位移和镜像。视图保持 186 × 248 逻辑点，PNG 为 186 × 248 或 372 × 496 像素。素材与输出图的 SHA-256、动作元数据、环境和源码提交进入 manifest。渲染成功后的人工视觉状态仍为 `pending`。

播放循环在全部素材预热后按墙钟计时，每个场景 drain 有界 trace，检查事件连续、旧帧不覆盖、缓存不再增长、收尾无活动计时器和 Core 行不变。每 5 秒只采样本次 Renderer 的 CPU/RSS，JSONL 流式保存，失败也保留摘要。定时循环明确关闭逐次 PNG 导出。

CI 机器实测系统“减少动态”为 true，因此桌宠正确拒绝动态动作。合成 CI 显式使用 `--fixture-system-reduce-motion off`，并另以 `on` 验证正确拒绝。输入只作用于 instrumentation 测试进程；报告保留原始系统值及有效输入。生产构建不读取该变量，原画 `--pack` 拒绝 fixture 参数，系统偏好不写入。

## 3. 整合前已经归档的本轮证据

以下数值来自 **`ee8dcb13b6a63414b1527ad7317917b553de1565`**，早于 PR #57 整合，不冒充 A2 原画或整合后结果。测试 checkout 为 `e12fa5905ee63c7310d7a1016177437f7e249fb4`，macOS 15.8.2 / arm64，工作区干净。

| 检查 | 结果 |
|---|---|
| 基础回归 | 66 项 Python、12 项 Node、C++ 几何、Chromium 预览通过 |
| 原生构建与夹具 | 生产 / instrumentation 编译通过；当时的 8 组播放器与 8 组共享视图检查通过 |
| 图库工具 | 41 场景 / 164 PNG；逐张哈希、大小、尺寸已核对 |
| 手动播放循环 | 请求 120 秒，实际 **121.970335 秒**；12 类场景共 31 次 |
| 原生事件 | 33 个快照、199 条连续事件、0 丢失 |
| 缓存与退出 | 图像 27、表情 8 保持稳定；结束待机、0 活动计时器、Renderer 退出码 0 |
| Core | 42 张受保护表全行不变 |
| Renderer 资源 | 25 个样本；RSS 82.66–105.31 MiB；`ps` CPU 读数 0–1.4% |
| 减少动态负向用例 | 六个动态片段被禁用，0 秒测量、0 计时器；底层驻留报告保留 failed，CI 的“正确拒绝”断言通过 |

三次休闲片段为 4789.002 / 4648.213 / 4699.439 ms，均满足既有逐边界 220 ms、总长 350 ms 容差。CPU 读数为 `ps` 的进程累计平均采样；这里记录短时合成观测，不外推常驻性能。

[Avatar run 45531643237](https://github.com/lgw2023/U-AETHERIA/actions/runs/45531643237) 的三个 job 和 [Documentation run 45531643402](https://github.com/lgw2023/U-AETHERIA/actions/runs/45531643402) 均通过。原生 job 为 [138928135888](https://github.com/lgw2023/U-AETHERIA/actions/runs/45531643237/job/138928135888)。完整数值和来源在[本轮证据 JSON](avatar-appearance-review-2026-11-25.json)。

| Artifact | ID | ZIP SHA-256 |
|---|---|---|
| 原生播放器 | 14984832898 | `5493a981adfee3042b011c859598884374ca8c00f378b550709b21985c73caf1` |
| 视图与图库 | 14984697900 | `49b76a2b6d52cbf258e57ad2e38f1f0ebd6dc30ba6bd743534c47ce1c01491d0` |
| 播放循环与动态门禁 | 14984697902 | `b502786fe339c430dae223d84c32e4a64d5726abae0c606c0f23d15624fb2dc8` |

三个 ZIP 已核对哈希。图像和完整日志按 CI 保留 14 天；源码中的 JSON 长期保存非图像结果及索引。首轮视觉夹具的错误颜色读数已改为重新解码最终 PNG 的原始 8 位 sRGB 通道，原颜色、alpha 和几何容差保留。

## 4. PR #57 整合检查与最终运行

- 保留新主线的 WorkshopPlayer / WorkshopFollower、逐次截图、pollMetrics、退出清理及完整绑定会话入口。
- PetWindow 只合入共用视图构造与 instrumentation 动态输入；生产行为继续沿用主线。
- 合成图像输入采用最新 DeepSeek crop 与背向帧位移；CI 核对 8 个表情的原生尺寸为 468 × 552。
- 独立循环默认值统一为项目的 1800 秒，并与绑定会话证据分开命名。

整合代码头为 **`7c371a0dc89cc4f97f22adba6a660b13831c68b9`**，测试 checkout 为 `33ea43d543c78b7ee473ee9fbe17dd2c73da6e04`，工作区干净。环境 macOS 15.8.2 / arm64。[Avatar run 45534662213](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662213) 的三个 job 与 [Documentation run 45534662203](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662203) 全部通过，合并过程见 [PR #58](https://github.com/lgw2023/U-AETHERIA/pull/58)。

| 整合检查 | 实际结果 |
|---|---|
| 基础回归 | 75 项 Python、12 项 Node、C++ 几何、Chromium 预览及源码边界检查通过 |
| 原生构建与夹具 | 生产 / instrumentation 均编译通过；9 组播放器、8 组共享视图检查通过 |
| 图库 | 41 场景、164 PNG 的哈希、大小与尺寸全部核对；八表情为 468 × 552 原生图像尺寸，背向位移采用 20/256 |
| 连续手动播放 | 请求 120 秒，预热后实测 **123.083205 秒**；12 类场景共 32 次 |
| 原生事件与缓存 | 34 个快照、199 条连续事件、0 丢失；图像缓存 27、表情缓存 8，预热后稳定 |
| 收尾与 Core | 结束待机、0 活动计时器、Renderer 正常退出码 0；42 张受保护表全行不变 |
| 资源观测 | 25 个样本；RSS 91.20–94.44 MiB，`ps` CPU 读数 0–1.9% |
| 减少动态负向检查 | 显式 `on` 时预检拒绝动态播放，实际测量 0 秒、活动计时器 0、Core 未变；CI 的正确拒绝断言通过 |

完整构建、预热、测量和收尾耗时 189.386309 秒；123.083205 秒只计预热后的手动场景区间。三次休闲片段在 4613.734 / 4550.749 / 4851.417 ms 完成，保持既有总长 350 ms 容差。资源数值是本次短时合成观察，CPU 按 `ps` 的进程累计平均读取。完整常驻标准仍为 1800 秒，A2 原画绑定会话结果另行保留。

| 整合 Artifact | ID | ZIP SHA-256 |
|---|---|---|
| 原生播放器 | 14987126234 | `9ed08f1480d74b3cc389696ad1436b03cd7b239bab6bc1ea98f5e5577a92cc06` |
| 视图与图库 | 14986952025 | `9f3ea8660fa489de435fddc4139e6a5d549d80912ec423e2b8ded800235e7be9` |
| 播放循环与动态门禁 | 14986907036 | `58cd00f3bb7059f5265d0bd99b4f5c01c3e1c3745c86c5516080b38678311a6f` |

上述 ZIP 均已下载核对哈希；非图像结果长期保存于[本轮证据 JSON](avatar-appearance-review-2026-11-25.json) 的 `integration` 节点。构建脚本执行位保持 `100755`，原主线两个验收入口及 A2 清理逻辑完整保留。

## 5. 后续推进

DeepSeek 原画视觉和完整常驻已闭合本阶段验收。后续日常修改使用合成 CI 保护已有修复；物理 2× 屏幕与 iPhone 在安排相应平台验证时单列结果。栖光按正式女性参考继续 P1 母版与八表情制作。操作说明归[本机入口](../../spikes/avatar/pet/README.md)，任务状态归[交付计划](../art-direction/delivery-plan.md)。
