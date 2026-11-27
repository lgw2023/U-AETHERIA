# 栖光 C03 制作基线与选型资料归集记录

**日期：** 2026-11-27 · **阶段：** OD-041 / ART-W03 → ART-W06 输入准备 · **任务：** [Issue #94](https://github.com/lgw2023/U-AETHERIA/issues/94)。

**当前状态：** 资料索引、只读核验工具、决策子项和本地任务已准备；本机全量原件核对、新编排对照及最终四组门禁待执行。此状态不改变已通过的 R02 或此前原画阶段。

## 1. 已核对的基线

GitHub 查询确认最新 main 为 `a08f5db2fb177c8a7a6d310c14166396ab4f5702`，PR #93 已合并、Issue #92 为 Completed。R02 最终受测提交 `603a1c132941d1e3de179ec3afec8c07cdc1f960` 与合并提交的 tree 均为 `77a2689bcf47fc6fb23c23ebb9353246e882c96e`。

已读取最新 AGENTS、CONTRIBUTING、文档协同规范、OD-041 与相关美术/质量规范。本地干净检出从83f4710同步至上述主线；4个真实Git提交、3个版本文件树及24个增量blob逐一核对Git对象摘要，连接性检查通过。没有覆盖后续主线内容或私有原图。

## 2. 本阶段修改

- 新增[选型证据与制作基线](../art-direction/qiguang-c03-selection-review.md)：身份、比例、原件版本、历史接受范围、最小对照顺序及ART-W06交接输入。
- 新增[机器审阅索引](../art-direction/qiguang-c03-review-index.json)和[只读核验工具](../../spikes/avatar/art-preview/verify-review-index.py)：来源字段、原件摘要、语义别名及完整轮依赖可重复核对。
- OD-041分项登记C03、表情、正侧背/半身、关键姿势及R02已验收结果；ART-QA新增栖光独立证据映射，保留原DeepSeek表。
- 更新当前导航、通用Q版/表情规范的角色实测引用和[本地Codex任务](../art-direction/prompts/qiguang-c03-selection-local-codex-2026-11-27.md)。
- `art-preview`检查组增加来源核验及8项Python工具专项；保留现有Node/Chromium流程。播放源码、生产Asset/Presentation/Binding契约未在本轮修改。

## 3. 索引与实际核验

| 项目 | 实际结果 |
|---|---|
| 来源记录 | 9份已有JSON |
| 字段绑定 | 162处文件名/字节数/摘要及分组引用，一致 |
| 语义对象 | 51项 |
| 唯一文件摘要 | 50个；E02/P00同字节，其他共享入口按已登记别名引用 |
| 分组 | references 2、master 1、expressions 8、turnaround 3、halfbody 8、keyposes 6、cycle-r02 28；各组有共享对象，不能直接相加 |
| R02完整轮 | 27件必需，P03为可选静态对照 |
| 默认来源核验 | 退出0；未指定素材根时原件检查明确`not_run` |
| 真实原件核验 | 本环境已有C03原件1件，命中master所用E02别名；1 checked / 1 read；大小与SHA匹配，读取后字节未变 |
| 新原画目视 | 本阶段0次；此前各阶段验收作为引用证据 |

实际读取原件为 `qiguang-master-c03-e02-raw.png`，1,081,243 bytes，SHA-256 `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`。其余49个唯一文件未在本环境读取，交本地已有目录核对；没有把来源记录一致当作原件齐全。

## 4. 工具专项与审查

8项Python专项通过：当前源记录及B02对象隔离、字段漂移、别名和可选缺件、错误摘要/字节数、同名多来源冲突、非递归/符号链接、必需缺件和输出不覆盖、非法JSON受控失败。

另以合成字节独立核对R02最小27件、C03别名满足P00、跨选keyposes时P03恢复为必需、错误可选原件及第二根同名M01冲突。上述是工具检查，没有新增原画验收。

独立审查发现初稿的`files_read`包含拒绝读取的候选。交付前已修正：`files_checked`为候选数，`files_read`只数成功读取；现有测试确认符号链接为1 checked / 0 read，真实C03为1 / 1。原始检查记录保留，新回执另存。

| 仓库外脱敏回执 | bytes | SHA-256 |
|---|---:|---|
| `od041-index-checks/final-source-records.json` | 814 | `6060eece6020f157e9d71adc0e5d783f161bcdab4edb3f82680184cdcf7f8460` |
| `od041-index-checks/final-actual-master.json` | 1414 | `a9eefaa1d1abc5554f298132cd00383e57ffdbc516174ddc1490aecace307c39` |

源码与其他回执摘要见[配套JSON](qiguang-c03-selection-2026-11-27.json)。这些检查发生在本阶段准备工作树；提交后的可执行检查将与实际受测SHA一起记录到Issue #94关联PR。最终本机四组仍须在干净最终head执行。

## 5. 本地接续与完成条件

1. 从当前账户已有目录按索引核对全套原件，记录语义对象与唯一摘要两个口径；保留真实缺失/冲突结果。
2. 依选型入口编排身份/视角、表情/半身、关键姿势/R02样片对照。复用旧截图或录像时引用原摘要，新观察独立记证。
3. 依据实看确认ART-W06的静态回退、表情、首个可结束序列动作和遮挡参考输入。已接受的M01起伏、M02步幅及旧阶段差异继续有效。
4. 完成文档回写、DCO和最终干净head的四组及适用专项，核对SHA后按既有授权合并并关闭Issue #94。

本轮未执行新原画网页实播、macOS原生接入、物理2×、iPhone、分层/Live2D或新的30分钟常驻。GitHub Actions保持关闭。OD-041按子项推进，资料归集完成不等于整个OD关闭。
