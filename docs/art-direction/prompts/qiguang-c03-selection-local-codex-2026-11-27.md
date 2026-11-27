# 本地 Codex：栖光 C03 制作基线与 OD-041 选型证据

**日期：** 2026-11-27 · **任务：** [Issue #94](https://github.com/lgw2023/U-AETHERIA/issues/94)。

## 可直接粘贴的简版任务

```text
请接续 U-AETHERIA Issue #94，完成栖光 C03 基础装选型资料的本机核对与合并收尾。先读取最新 AGENTS.md、CONTRIBUTING.md、本提示词及 qiguang-c03-selection-review.md，核对最新 main 和本阶段 PR；启动基线为 a08f5db2fb177c8a7a6d310c14166396ab4f5702。R02 的 #93/#92 已验收合并/Completed，保持该结论。

复用本机已有正式参考、C03八表情、S04/背视B02、8半身、P00–P05和R02的28图目录，以及各阶段原画证据。运行 verify-review-index.py，显式指定各素材目录，核对源记录与必需原件；保留缺失/不匹配实况，原图和完整回执留仓库外。

依 selection-review.md 的顺序做一次新编排对照：身份/正侧背、三组重点表情与半身、关键姿势及已验收R02完整样片。可以复用旧截图/录像，明确引用来源；没有换图或改播放器时不重跑旧全量原画专项。逐项记录具体观察，确认ART-W06后续静态回退、表情和首个序列动作交接输入。

更新本阶段MD/JSON、OD-041子项、导航和Issue/PR。在最终干净提交执行索引专项、git diff --check、public_guard及python3 scripts/local_checks.py；四组全0、SHA一致且本阶段专项通过后按既有授权合并并关闭Issue #94。使用当前账户，Actions保持关闭，本轮不新增30分钟常驻。回报原件对象/唯一摘要计数、别名与缺项结果、新旧证据区分、对照结论、受测/合并SHA、四组退出码和下一制作项。
```

## 1. 目标与完成范围

把分散阶段的已验收原图、网页证据和能力说明整理成能交给下一制作/适配阶段使用的固定基线。产品定位继续采用 DeepSeek 默认主角/P0、栖光原创女性辅助角色/P1、模型拟人化角色暂缓新增制作。OD-041 分项记录进展；本任务不以整个 OD 关闭为完成条件。

本阶段交付是新资料索引、来源核验工具、选型对照记录及 ART-W06 输入表。C03、八表情、跨形态、关键姿势和 R02 的既有通过结果继续有效。

## 2. 基线与必读文件

- 启动 main：`a08f5db2fb177c8a7a6d310c14166396ab4f5702`，执行时刷新后续更新。
- R02 最终受测：`603a1c132941d1e3de179ec3afec8c07cdc1f960`；两者文件树一致。原画取证源码 `92f1e54f41e128ab722b0d9beec17ab1857d3ced`。
- [项目约定](../../../AGENTS.md)、[贡献规范](../../../CONTRIBUTING.md)、[文档协同](../../implementation/documentation-coordination.md)、[本地门禁](../../delivery/ci-cd.md)。
- [本阶段入口](../qiguang-c03-selection-review.md)、[机器审阅索引](../qiguang-c03-review-index.json)、[OD-041](../../implementation/open-decisions.md#od-041)、[ART-QA](../asset-quality-standard.md)。
- [正式角色设定](../official-character.md)、[R02 阶段报告](../../quality/qiguang-book-cycle-c03-r02-2026-11-26.md)、[原画/建模交接](../live2d-production.md)、[预览器说明](../../../spikes/avatar/art-preview/README.md)。

## 3. 输入与工作目录

从当前登录账户已有交付目录定位原件及证据；不要求负责人重新下载、切换账户或重复点授权。选择当前账户可写的独立检出及仓库外证据目录。需要重跑 synthetic 时，检出的上级目录也应可写，避免 #93 首次运行的卷根权限问题。

按完整原文件名和摘要核对正式两参考、全身八表情、S04/背视B02、八半身、六关键姿势和R02原28图。主索引对书本、接触、下沿、补帧分别命名；背视 B02 与书本 B02 不可互相代用。

同字节文件可命中已登记别名。全身 E02 与 P00 同字节，不为满足对象计数而重新编码/复制；选用 E07 第二稿、M01 第四稿、M02 第一稿，保留 B04 第五稿。REF-01/REF-02 的 Release 原件和后来上传副本分别按各自摘要记录。

`OD041_OUT` 指向新建的仓库外目录；下列素材变量分别指向包含原件的实际目录，若文件位于 `raw/`，直接指向 `raw/`。工具只查根目录直接文件，不扫描整台机器。

## 4. 核验命令与必要专项

从仓库根执行：

```sh
python3 -B spikes/avatar/art-preview/verify-review-index.py
python3 -B spikes/avatar/art-preview/tests/test_verify_review_index.py

python3 -B spikes/avatar/art-preview/verify-review-index.py \
  --asset-root "$OD041_REFS" \
  --asset-root "$OD041_EXPRESSIONS" \
  --asset-root "$OD041_TURNAROUND" \
  --asset-root "$OD041_HALFBODY" \
  --asset-root "$OD041_KEYPOSES" \
  --asset-root "$OD041_CYCLE" \
  --require-assets --output "$OD041_OUT/input-review.json"

python3 -B spikes/avatar/art-preview/verify-review-index.py \
  --group cycle-r02 --asset-root "$OD041_CYCLE" \
  --require-assets --output "$OD041_OUT/cycle-review.json"
```

如某组分散在多个已知目录，可继续重复 `--asset-root`。报告出现同名不同字节、错误摘要或缺件时核查来源；不要改写索引去迎合错误文件。无 `--asset-root` 的默认运行只验证登记一致性，不能算原件已取得。`--require-assets` 才将所选组的必需缺件作为失败；P03 在 R02 组为可选静态对照。

必要专项检查来源引用、别名、缺失输入、摘要/字节不匹配、同名冲突及导出实际内容。代码修改后运行相应测试；未修改运行播放器时沿用 R02 原画验收和现行自动回归。

## 5. 新编排选型对照

使用[选型入口第 4 节](../qiguang-c03-selection-review.md#4-选型审阅的最小顺序)的顺序：

1. 核对两正式参考、C03、S04、背视B02的固定识别点，注明所用原件或既有截图。
2. 观察全身 E01↔E06、E02↔E07、E03↔E08、E04/E05，以及匹配半身。记录小档识别与全身/半身构图关系。
3. 对照 P00–P05 和已验收 R02 三条样片，确认阅读、回视、收手回待机的制作输入可交接。旧录像可直接使用并核摘要；新播放则单独记录实际提交、时长和来源。
4. 记录需要下一阶段制作的资源结构、静态回退、能力映射与手书遮挡输入。

每项注明 `reused_evidence` 或 `new_observation`，附文件摘要/来源、具体观察和结论。无素材或未观看的项目如实列缺项，不按索引通过推断美术通过。无需重复历史全部四背景截图、全部脚本控制或已完成 R02 六次实播；若发现新问题，缩小到受影响对象复核。

两档沿用 186×248 / 372×496 CSS px。物理 2×、iPhone、栖光原生接入、分层/建模、发行仍各自专项。已接受的 M01 靴底起伏、M02 45/33 上移步幅和旧阶段局部差异保留结论。

## 6. 回写、最终门禁与合并

将实际结果回写：

- `docs/quality/qiguang-c03-selection-2026-11-27.md` 与同名 JSON：原件核验、对照观察、工具专项、平台/提交和证据摘要。
- 本阶段入口、OD-041 子项和受影响导航：登记资料已齐或具体缺项，明确 ART-W06 下一交付。
- Issue #94 与对应 PR：实际受测 SHA、四组结果、证据目录的脱敏索引及未执行项。

先完成文档和 DCO 提交，再对最终干净 head 运行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 -B spikes/avatar/art-preview/verify-review-index.py
python3 -B spikes/avatar/art-preview/tests/test_verify_review_index.py
python3 scripts/local_checks.py --output-parent "$OD041_OUT/final-checks"
```

核对 `contracts / synthetic / art-preview / native-workshop` 全 0、`clean_commit=true`、前后 SHA 与最终 PR head 一致、本阶段原件和对照专项通过，按既有授权转正并合并，Issue #94 关闭为 Completed。合并后核对包含受验版本；若 head 变化影响结果，补验后再记录。GitHub Actions 保持关闭，本轮只执行既有短驻留，不新增 30 分钟常驻。

## 7. 回报格式

1. 启动 main、最终受测 head、合并 main，以及文件树/祖先核对。
2. 索引语义对象、唯一 SHA 数、实际命中、别名、缺失/不匹配/冲突数；两个核验 JSON 的摘要。
3. 新编排对照逐项观察，区分复用的历史证据与本次新执行；没有新执行的历史专项不重复计数。
4. 工具专项和四组退出码、干净提交状态、运行环境、仓库外证据索引与摘要。
5. ART-W06 可直接使用的输入、剩余制作项和下一交付；OD-041 整体及各子项状态。
