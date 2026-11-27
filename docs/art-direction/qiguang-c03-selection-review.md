# 栖光 C03 基础装选型证据与制作基线

**版本：** C03 selection R01 · **日期：** 2026-11-27 · **任务：** [#94](https://github.com/lgw2023/U-AETHERIA/issues/94)。

**启动基线：** `main@a08f5db2fb177c8a7a6d310c14166396ab4f5702`。本页归集已验收原画与网页样片，供 [OD-041](../implementation/open-decisions.md#od-041) 和 ART-W06 制作交接使用。本机已从七个目录核对全部 51 个语义对象（50 个唯一摘要），完成两档选型对照。逐项观察与证据摘要见[本机对照记录](../quality/qiguang-c03-selection-2026-11-27.md)，最终提交的四组结果见[PR #95](https://github.com/lgw2023/U-AETHERIA/pull/95)。

## 1. 本次使用的制作基线

栖光采用已验收的 **C03 短发基础装、约两头身 Q 版**，全身表情沿用 E01–E08 R01（E07 第二稿），跨形态沿用侧视 S04、背视 B02 与八表情半身 R01，取放书样片沿用完整节奏 R02（M01 第四稿、M02 第一稿）。这些原件及已接受的局部差异共同构成下一制作阶段的对照。

| 决策层次 | 当前记录 | 本轮处理 |
|---|---|---|
| 角色定位 | DeepSeek 为默认主角/P0；栖光为项目原创女性辅助角色/P1；模型拟人化角色独立排期 | 沿用 Founder 已确认方向，见[正式角色设定](official-character.md) |
| 基础装制作 | C03 母版、表情、视角/半身及 R02 网页样片均有已通过记录 | 将实际版本、来源与覆盖范围汇入同一入口 |
| 后续适配 | 静态回退及序列帧可用于首个资源交接样本 | 按第 6 节准备 ART-W06 输入，实际接入另行验收 |
| 其他制作/平台 | 替代衣装、分层补绘、Live2D、原生资源接入、物理显示器与 iPhone | 保持各自阶段，不将资料归集扩展为这些验收 |

本页没有新增默认表情、自动动作频率或 Profile 规则。相关语义继续由 [OD-010](../implementation/open-decisions.md#od-010) 与既有 [Presentation](../specifications/avatar-presentation-coordinator.md)、[Binding](../specifications/outfit-and-presentation-binding.md) 管理。

## 2. 身份与构图对照

| 项目 | 已选原件中的基线 | 后续制作的使用方式 |
|---|---|---|
| 脸与眼 | 圆润脸颊、小下巴，上紫下金的眼睛；E02 自然睁眼、闭口 | 以 C03/E02 原件定位眉眼口；八表情形状以各自已验收图为准 |
| 发型 | 墨蓝齐颈短发、浅蓝发梢，保留翘发与发束轮廓 | 采用 REF-01 的短发方向；REF-02 提供脸部、饰品和衣装配色对照 |
| 非对称标记 | 正面画面右侧金星与垂带，左侧腿带；背面左右随视角转换 | 侧视 S04、背视 B02 各自使用专用图，记录实际朝向 |
| 基础衣装 | 月白披肩式外衣，深蓝肩缘与袖口、金边、蓝短裤、深色短靴 | 参照原件的色块和明暗，不凭本页文字重新生成一套配色 |
| 全身画布 | 1086×1448、8-bit RGBA，3:4，保留完整透明画布 | 后续修订保留相机、头部尺度和留白，逐帧包围盒不是自动裁紧依据 |
| C03 语义测量 | 约 1.9 头身；双靴锚点约 (554,1322)，脸部中心约 (555,654) | 引自母版测量，属于近似标注；原件与实看优先，不强制所有动作逐像素锁定 |
| 半身 | 固定源窗 `[0,0,1086,1024]`，输出 1086×1024 | 沿用已验收派生图；全身/半身切换保留已记录的构图差异 |
| 网页审阅尺寸 | 186×248、372×496 CSS px，DPR 1、100% 缩放 | 两档分别读脸、手势与轮廓；第二档是放大舞台 |

依据：[正式原件核验](../quality/qiguang-reference-intake-2026-11-25.md)、[C03 母版](../quality/qiguang-master-candidate-2026-11-25.md)、[跨形态与半身](../quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md)。母版约 1.9 头身和实际画布是本角色已经采用的结果；[通用 Q 版规范](chibi-design.md)中的早期建议尺寸与比例继续作为其他试制的建议。

## 3. 已验收资料目录

完整原文件名、字节数、SHA-256、别名与来源 JSON Pointer 由[审阅索引](qiguang-c03-review-index.json)维护。索引按对象命名；`turnaround.B02` 是背视，`book.B02` 是低位持闭书。仅看短编号无法区分这两件素材。

| 资料 | 本次采用的版本 | 可复用的实际证据 |
|---|---|---|
| 正式参考 | Release 的两张女性参考原 PNG | [原件核验](../quality/qiguang-reference-intake-2026-11-25.md)，与后来上传副本的字节记录分开 |
| 母版/平静脸 | C03 / E02；P00 与其同字节 | [#61 / PR #67](https://github.com/lgw2023/U-AETHERIA/pull/67)、[母版报告](../quality/qiguang-master-candidate-2026-11-25.md) |
| 全身八表情 | E01–E08 R01，E07 第二稿 | [#69 / PR #71](https://github.com/lgw2023/U-AETHERIA/pull/71)、[八表情报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md) |
| 视角与半身 | S04、背视 B02、八张固定窗半身 R01 | [#73 / PR #74](https://github.com/lgw2023/U-AETHERIA/pull/74)、[跨形态报告](../quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md) |
| 关键姿势 | P00–P05，静态保持与五条分镜 | [#77 / PR #78](https://github.com/lgw2023/U-AETHERIA/pull/78)、[关键姿势报告](../quality/qiguang-keyposes-timing-c03-r01-2026-11-26.md) |
| 书本及接触 | 书本 B01–B06（B04 第五稿），T01–T06 | [书本](../quality/qiguang-book-transitions-c03-r01-2026-11-26.md)、[接触](../quality/qiguang-book-contact-c03-r01-2026-11-26.md) |
| 下沿出入 | U01–U06、D01–D05 | [#86 / PR #88](https://github.com/lgw2023/U-AETHERIA/pull/88)、[下沿报告](../quality/qiguang-book-boundary-c03-r01-2026-11-26.md) |
| 整段与平滑补帧 | R01 对照；R02 加 M01 第四稿、M02 第一稿 | [完整 R01](../quality/qiguang-book-cycle-c03-r01-2026-11-26.md)、[R02 / #93](../quality/qiguang-book-cycle-c03-r02-2026-11-26.md) |

R02 最终受测提交为 `603a1c132941d1e3de179ec3afec8c07cdc1f960`，合并提交为 `a08f5db2fb177c8a7a6d310c14166396ab4f5702`，文件树一致；原画取证源码为 `92f1e54f41e128ab722b0d9beec17ab1857d3ced`。后续两次提交只补文档与记录。[PR #93 回执](https://github.com/lgw2023/U-AETHERIA/pull/93)

R02 历史验收包含两档各三次真实运行、另六次 R01 对照、123 对 PNG/UI JSON、64/64 同页像素比较和 16 次选定阶段中断。控制页末次 `dropped=236`；实际分批导出拼合后共 991 条去重事件、截至各页末次导出的区间缺口为 0。以上保留原统计口径，不作为本阶段新执行量。

## 4. 选型审阅的最小顺序

本地 Codex 复用已有原件、截图、录像和 UI JSON，核对索引后记录一次新编排的对照结果。素材和播放器未改动时，不重做各历史阶段的全量四背景专项。

1. **身份与视角：** REF-01/REF-02 → C03 正面 → S04 左侧视 → 背视 B02 → C03。核对短发、金星、腿带、衣摆和视角关系，引用已接受的侧视水平位置与背视落脚差异。
2. **表情与形态：** 全身 E01↔E06、E02↔E07、E03↔E08；再看 E04/E05，以及对应半身。记录小档可辨性与全身/半身构图差异，采用已验收 E07 第二稿。
3. **姿势与完整样片：** P00–P05 对照；使用 `pose-preview.html` 的 `cycle-r02` 组和已归档 R02 录像看取书、阅读、放书、回待机。需要现场播放时使用同一已验收源码与原件，记录这次是否实际运行，不沿用旧时长充作新实测。
4. **交接确认：** 记录哪些输入已经齐全，哪些能力已有网页证据，哪些需要后续原生或建模制作。发现新的具体问题才建立对应修订项。

| R02 脚本 | 段数 / 依赖 | 配置时长 | 自然完成 / 减少动态 | Stop |
|---|---:|---:|---|---|
| `cycle-r02-pickup` | 16 / 16 | 3480 ms | P04 | P00 |
| `cycle-r02-putdown` | 15 / 15 | 3180 ms | P00 | P00 |
| `cycle-r02-full` | 32 / 27 | 8360 ms | P00 | P00 |

28 图目录含可选静态对照 P03。M01/M02 各保持 120 ms，B06 阅读 1600 ms，P04 回视 400 ms，末 P00 300 ms。J12 的小幅落脚回升、J03 的 45/33 源像素书体步幅及其他历史已接受差异继续有效。

## 5. 核验工具与证据判读

从仓库根运行：

```sh
python3 -B spikes/avatar/art-preview/verify-review-index.py
```

默认核对索引结构、文件别名、摘要与引用的仓库记录，原件检查记 `not_run`。本机准备仓库外的新证据路径，按[完整执行任务](prompts/qiguang-c03-selection-local-codex-2026-11-27.md)重复提供实际素材根目录：

```sh
python3 -B spikes/avatar/art-preview/verify-review-index.py \
  --asset-root "$OD041_REFS" \
  --asset-root "$OD041_EXPRESSIONS" \
  --asset-root "$OD041_TURNAROUND" \
  --asset-root "$OD041_HALFBODY" \
  --asset-root "$OD041_KEYPOSES" \
  --asset-root "$OD041_CYCLE" \
  --require-assets --output "$OD041_OUT/input-review.json"
```

各根目录只查直接匹配的原文件名；嵌套 `raw/` 应将该 `raw/` 目录显式传入。相同字节的 C03/E02/P00 可以通过已登记别名命中，无须复制成多份。`--group cycle-r02` 可只核对完整轮的 27 件必需输入和可选 P03。

核验输出区分原件 `verified / missing / mismatch / conflict` 和未执行状态。摘要匹配证明文件对应登记版本；美术判断另记。完整原图、回执与新对照留仓库外，公开记录使用相对证据名和摘要。

## 6. 下一交付：ART-W06 最小资源交接

2026-11-27 已由[Issue #97](https://github.com/lgw2023/U-AETHERIA/issues/97)承接：原件准备器、独立原生入口和专项驱动已实现，执行见[原生样本brief](qiguang-native-sample-production-brief.md)和[本地任务](prompts/qiguang-native-sample-local-codex-2026-11-27.md)。本节继续定义已验收制作输入；新原生结果归[独立报告](../quality/qiguang-native-sample-c03-r01-2026-11-27.md)。

以下是下一工程阶段的输入要求；本轮完成资料归集后可直接据此开工。

| 交接内容 | 现有输入 | 下一阶段需产出的具体项 |
|---|---|---|
| 中性首帧与静态回退 | C03/E02/P00 同字节透明图 | 在目标原生入口确认首帧、失败保留与回退；记录源图摘要 |
| 表情 | 全身八单图、匹配半身八单图 | 明确所选呈现形态与资源映射；兼容当前视图的整图替换方式，逐表情实看 |
| 首个动作样本 | R02 三条有序时序、明确时长/终态/Stop | 评估现行播放器可直接表达的部分，形成适配清单与一个可结束动作的原生验收；差异进入既有契约流程 |
| 能力缺项 | 尚无栖光四向行走序列、分层模型或语音口型验收 | 在资源能力表记录未提供及静态替代，不用其他角色的结果补齐 |
| 分层与建模 | 原画和手书遮挡已有可视对照，尚无分层源稿 | 另交可编辑图层、隐藏区补绘、手/书前后关系及最小变形样本，见[制作交接规范](live2d-production.md) |
| 来源与用途 | 正式参考、生成提示词、原件摘要及修改链 | 按 [Asset Pipeline](../specifications/asset-pipeline.md) 和 OD-012 核对实际包及目标用途 |

首个接入样本可先使用静态图与已验收 PNG 序列；这份审阅索引不作为生产 Asset manifest。最终 Renderer、资源契约、自动语义及发行资格沿现有定义入口处理。

## 7. 本阶段完成条件

- 审阅索引与来源记录一致，本机原件缺项和不匹配均有明确结果；必需原件齐全。
- 新编排的角色对照形成实际观察，复用与新执行证据分别登记。
- OD-041 子项、[ART-QA 对应范围](asset-quality-standard.md#8-栖光-c03-独立证据映射)和导航与已验收成果一致。
- 最终干净提交运行项目四组及索引专项，受测 SHA 与 PR head 一致后按既有授权合并；Actions 保持关闭。

Issue #94 完成表示本阶段资料归集和交接准备完成，OD-041 的分层、生产接入、其他衣装及平台/发行子项仍按实际工作推进。
