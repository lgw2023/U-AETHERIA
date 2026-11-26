# 栖光 C03 取放书平滑补帧 R02：准备记录

**日期：** 2026-11-26 · **Issue：** [#92](https://github.com/lgw2023/U-AETHERIA/issues/92) · **状态：** `pending_sources`。\
**基线 main：** `b21eae39235bf9c73c077de2c53ca7e191a8cede` · **分支：** `art/qiguang-book-cycle-r02-20261126`。\
**入口：** [制作 brief](../art-direction/qiguang-book-cycle-r02-production-brief.md)、[本地 Codex 任务](../art-direction/prompts/qiguang-book-cycle-r02-local-codex-2026-11-26.md)、[机器记录](qiguang-book-cycle-c03-r02-2026-11-26.json)。

## 1. 已验收基线

已核对 [PR #91](https://github.com/lgw2023/U-AETHERIA/pull/91) 合并、[#89](https://github.com/lgw2023/U-AETHERIA/issues/89) Completed。最终受测 `38565af0c6894ab153bea1d64a4c1c6bdcaef1a2` 与合并 main 文件树均为 `6613f07060307f07a56e36834b02fd3d003914eb`。A8、DeepSeek 及此前外观成果保持。

R01 本机两档三段共 6 次完整实播、389 对真实 PNG/UI JSON、154/154 同页基准恢复、72 次选定阶段中断、18 项逻辑和 25 组 Chromium 均通过。四组均为 0，clean_commit=true，summary SHA-256 `b1d7a2ed8201849a03c8de4cf0a9d51ebd62efa98f411c44dde2776f8db6179b`；原画索引 SHA-256 `b0f16c49d52faf59cacfd5d71eefdb2baf6584cfb446412bf276420c8d809492`。完整依据归[R01 报告](qiguang-book-cycle-c03-r01-2026-11-26.md)和 [PR #91](https://github.com/lgw2023/U-AETHERIA/pull/91)，本轮不重复计为新执行。

R01 正常节奏已接受，下一步改善候选明确为 J12 空手收尾和 J03 入掌上移。B06 1600 ms 与 P04 回视 400 ms 保留；B04 第五稿及 U/D/T 系列原有接受差异不重新列为阻断项。

## 2. 本轮输入的实际可用状态

当前工作区没有此前完整 cycle 交付目录；四张关键端点中只取得 P00 的同字节 C03/E02 原件。已重算大小/摘要、完整解码并实际打开：1086×1448、8-bit RGBA，alpha 0–255；读取前后字节不变。

P00 的正面平静脸、画面右侧金星、墨蓝短发、披肩、短裤和双靴完整。双手自然下垂且略向外，手指放松微曲，手与身体有自然间隙；M01 的收尾目标以这张原件为准，不改成贴腿或握拳。

| 关键输入 | 实际取得 / 核验 / 目视 | 下一步 |
|---|---|---|
| P00 / C03 E02 | 已完成；1,081,243 bytes，SHA-256 `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63` | 保留原件 |
| B05 | 未取得，未重新解码或目视 | 回传原始 PNG，用于 M01 起点 |
| U06 | 未取得，未重新解码或目视 | 回传原始 PNG，用于 M02 起点 |
| T01 | 未取得，未重新解码或目视 | 回传原始 PNG，用于 M02 终点 |

三件缺失文件的原名、字节数和完整摘要列于[brief](../art-direction/qiguang-book-cycle-r02-production-brief.md#2-原件接收与画面约束)。仓库外 `r02-art-review/input-readiness.json` 记录本轮真实文件核对与 P00 观察，摘要绑定在本报告 JSON。历史报告包含 B05/U06/T01 的接受结果，但不等于当前会话已经取得或查看它们。

**本轮新生成图为 0，选稿为 0，原画未修改。** M01/M02、相关离线图卡/PDF/视频及新原画网页证据都尚未制作。仅在原始端点附件到齐并实际查看后继续。

## 3. 已确定的制作与工具规格

M01 是 B05→P00 之间的空手腕内旋/手指半收图；M02 是 U06→T01 之间的闭书上移桥接图。完整透明画布、人物身份与脚底基准保持；需要看原件后再给出实际书顶、掌边和靴底测量，不提前把目标数值当输出结果。

新 `cycle-r02` 组为原26目录加 M01/M02，共28 ID；P03只作静态对照，完整轮依赖27图。三条配置在原保持段内分配两张新图：

| 脚本 | 段数 / 配置时长 | 唯一依赖 | 自然 / 减少动态 | 原画实播 |
|---|---|---:|---|---|
| cycle-r02-pickup | 16 / 3480 ms | 16 | P04 | pending_sources |
| cycle-r02-putdown | 15 / 3180 ms | 15 | P00 | pending_sources |
| cycle-r02-full | 32 / 8360 ms | 27 | P00 | pending_sources |

Stop回P00且P00是播放依赖。T01原300 ms拆M02 120＋T01 180；B05原240 ms拆B05 120＋M01 120。U06 120、B06 1600、P04回视400及最后P00 300保持。版本 `pose-0.6`，新增 `palm-bridge`、`hand-return` 阶段标签，JSON schema仍为1。

口径校正：R01放书中2640 ms是B05起段，B05→P00切点为2880 ms；完整轮切点为8060 ms。R02放书M01为 `[2760,2880)`，完整轮M01为 `[7940,8060)`；入掌M02为 `[1120,1240)`。按实际Core导出核对，并与本机实际时刻分列。历史接受结论不因该起段/切点文字口径而重开。

## 4. 工程、素材与证据分开记录

| 项目 | 本轮状态 |
|---|---|
| 最新主线、#91 / #89 | 已核对合并和 Completed；完整源码已同步 |
| 关键输入 | 1/4 已取得、解码、摘要与目视；3/4 等待附件 |
| M01/M02 生成、选稿、原画审阅 | pending_sources；实际生成0次 |
| R02 工具、逻辑与源码保护 | 工作树20/20 Node通过，公开素材门禁、差异和4项语法检查均0；旧五组十五条及7个共用控制函数保持 |
| Chromium合成场景 | 27组定义，当前环境未执行；本机接续 |
| R02 离线校样、PDF、视频 | pending_sources，尚无对应产物 |
| R02 本机原画网页实播 | pending_sources；未继承R01通过数量 |
| 最终干净 head 四组 | pending |
| 当前交付方式 | Draft准备，等待三件端点原图及后续美术专项 |

本轮工程证据为Linux / Node v24.22.3的工作树检查，`r02-code-review/result.json` SHA-256 `9c9d7eeecfccf036e652c1cd32732b5b92d92d1e39060b93c29fa1b49ace2118`；实际配置 `timing-r02.json` 为 37900 bytes，SHA-256 `478c1180e92d90b9c1f70355f3b49a56a028077fe1571ec58b1723cf68a0a4ab`，包含R01与R02逐段对照。源码、输入接收和日志的完整摘要绑定在本报告JSON。回执计数器首轮把浏览器场景按错误注册名计数，修正后生成记录；未改应用源码，原尝试保留。

当前Chromium launcher退出127，实际实体缺失；Playwright 1.62.1可解析但其浏览器文件不存在，因此27组合成浏览器场景未执行。此状态与缺端点原图导致的原画专项待执行分别记录，最终干净head四组仍待本机。

## 5. 接续与完成条件

本地 Codex 先按任务提取 B05/U06/T01 三原件至仓库外目录，核 bytes/SHA-256/完整RGBA解码，保留原名和原字节，回报供用户上传当前会话的附件。不能以本机路径文字、历史截图或校样裁片替代原始 PNG。

新图取得后，完成两档浅深三图接缝、R01/R02同台正常速度比较、三段实播与新段控制/依赖/导入/清理，分别留真实截图、UI JSON、事件和时长。本轮工具合成通过只证明工具场景；原画是否改善收手和入掌必须实际审阅。

最终干净 head 四组全部0、clean_commit=true、受测SHA一致并完成新原画专项后按既有授权合并并关闭#92。当前缺源阶段保持Draft。Actions保持关闭，既有native-workshop门禁照常，不新增30分钟常驻；物理2×、iPhone和栖光原生接入继续各自专项。
