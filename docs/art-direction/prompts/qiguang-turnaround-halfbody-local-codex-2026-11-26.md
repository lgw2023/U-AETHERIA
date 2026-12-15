# 本地 Codex 阶段任务：栖光 C03 正侧背与匹配半身

**Issue：** [#73](https://github.com/lgw2023/U-AETHERIA/issues/73)
**工作分支：** `art/qiguang-turnaround-halfbody-20261126`
**启动 main：** `812587f61b607251bb82bf61053dffee4e28cf92`（PR #71 已合并）。
**提交前整合主线：** `9605ac7a25df529e71a3c2f74532a82146f11bee`（PR #72 / AVA-A5，16 个上游变更文件已保留，与本轮 8 份文档无路径重叠）。
**当前状态：** E02 首样离线构图确认；完整八张半身与真实网页待本机。保留视窗 `[0,0,1086,1024]`、原生输出 1086 × 1024，先核对最新 brief；不将首样结论扩写为整组裁切或新增侧背已正式验收。

## 可直接粘贴的任务

请接手 U-AETHERIA 栖光 C03 正侧背与匹配半身的本机派生、实际网页审阅和工程收尾。C03 母版及全身八表情 R01 已验收，#61/#69 保持完成；本阶段复用正面原件，接收新增左侧面、纯背面和 E02 半身首样，从本地已验收 R01 ZIP 的对应八张原件统一派生半身，不重新生成八种脸。

先读最新 AGENTS.md、CONTRIBUTING.md 和相关规范。继续使用当前 macOS 登录账户自动执行，GitHub Actions 保持关闭。所有素材、派生脚本、图板和含角色的取证放在仓库外；仓库只回写规格、摘要、脱敏报告和任务状态。本阶段不新增预览器、播放器映射、公共接口或资源契约字段。不要仅凭计划文档、首样或离线图提前合并 PR、关闭 #73。

### 1. 主线、任务与输入核验

1. 检查最新 `main`、Issue #73、工作分支及其 PR，记录完整 SHA 与工作树状态。安全整合后续更新，保留已有本地工作；不把本任务启动 SHA 当作永远不变的目标。
2. 阅读下列文档，以最新 brief 的实际记录为准：

   - `docs/art-direction/qiguang-turnaround-halfbody-production-brief.md`
   - `docs/art-direction/official-character.md`、`character-design.md`、`chibi-design.md`
   - `docs/art-direction/expression-library.md`、`asset-quality-standard.md`
   - `docs/art-direction/qiguang-reference-assets.json`
   - `docs/quality/qiguang-master-candidate-2026-11-25.md` 与同名 JSON
   - `docs/quality/qiguang-expressions-c03-r01-2026-11-25.md` 与同名 JSON
   - `spikes/avatar/art-preview/README.md`
   - `docs/delivery/ci-cd.md`

3. 接收仓库外首包 `qiguang-turnaround-halfbody-c03-r01-2026-11-26.zip`，工作目录拟为 `qiguang-turnaround-halfbody-c03-r01-delivery/`。按包内实际清单核对文件；缺少侧背图时准备提示词和参考素材交用户使用 Gemini 绘制，不用代码或占位图补造。新文件 SHA 与执行结果必须实算，不从文档计划推定。
4. 找到本机已验收的 `qiguang-expressions-c03-r01-2026-11-25.zip` 或其完整解压目录。既有记录的 ZIP SHA-256 是 `959494ab0992db7377812b8ddb4e304eb1d15b98a2738bdc21aff5fbd50628ad`。逐张核对 R01 机器记录 `sheet_assembly.sources` 中的文件摘要、字节数、1086 × 1448 RGBA 解码尺寸和 RGBA 摘要，E07 用已验收第二稿。
5. 正面 `raw/qiguang-c03-r01-front-e02.png` 必须与 C03 / R01 E02 字节相同：1086 × 1448 RGBA、1,081,243 bytes，SHA-256 `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`。不要为了更名重新编码。
6. 首包四张 raw 已齐。选定侧面 S04 为 `raw/qiguang-c03-r01-left-profile-e02.png`，1086 × 1448、801,211 bytes、SHA `a3a1c959da73494e204fbb490ca5f496fe9c25f18605ac7c0e5864728b804488`；背面 B02 为 `raw/qiguang-c03-r01-back.png`，1086 × 1448、905,484 bytes、SHA `4fd76a79a3fefeb225c664593aae2518b276efceec4d8658fe313328563e733a`。侧面为角色自身左侧近镜、面朝画面左，背面为纯背视；本机仍须实际查看，不把选稿等同于网页验收。

本轮制作工作区缺少的其余七张 R01 父图在此由本机已验收包恢复；若本机也缺件，准确回报所缺文件并保留既有验收状态，继续可完成的侧背和 E02 检查，不用生成式重画替代原件。

### 2. E02 首样确认与八张统一派生

首样为 `raw/qiguang-c03-r01-halfbody-e02.png`，**1086 × 1024 RGBA、854,674 bytes**，SHA `c5f36de63c687000bd0c1531625d98c78f1c58270a72faa84f403740e7fd5beb`。采用源图左上起始的 `[x,y,width,height]=[0,0,1086,1024]`，右/下边界不包含，即原宽复制源行 0–1023。原件和两档五背景/辅助线离线目视已确认保留翘发、星饰、脸、肩线、胸饰、整条腰带，下缘在腰带下；当前没有首样重画阻碍。本机保留此窗统一导出八张，再做实际网页检查。若完整组或网页发现需改窗的问题，整组统一修订，不对某张单独裁紧。

本阶段交付包已提供 **`tools/derive-halfbody.cjs`**，复用该固定视窗技术导出工具，不另写一份脚本。它使用 Node 与 pngjs 7，从最新 R01 JSON 的 `file_audit.files` 取得父图 basename、SHA 和尺寸；默认八件全部核验后才输出完整组。明确传 `--only-e02` 时仅输出一张首样，manifest 标为 `partial_e02`、列出未交付的另外七种表情，`sheet=null`，不会复制 E02 凑出八格。

将 `QIGUANG_DELIVERY` 设为本阶段包目录，`QIGUANG_R01` 设为本地已验收 R01 的解压根，`QIGUANG_HALFBODY` 设为仓库外新的或空的输出目录，且其父目录已存在。先确认交付脚本能解析本机已有 pngjs 7；已有依赖可复用。仅在缺少依赖时，把 `QIGUANG_TOOL_DEPS` 指向仓库外的工具依赖目录，再执行：

```sh
mkdir -p "$QIGUANG_TOOL_DEPS"
npm install --prefix "$QIGUANG_TOOL_DEPS" --ignore-scripts --no-audit --no-fund pngjs@7.0.0
export NODE_PATH="$QIGUANG_TOOL_DEPS/node_modules${NODE_PATH:+:$NODE_PATH}"
```

不修改仓库的 package.json、锁文件或 npm 依赖。核对上述首样结论与实际输入后，从仓库根执行默认完整组导出：

```sh
node "$QIGUANG_DELIVERY/tools/derive-halfbody.cjs" \
  --source-dir "$QIGUANG_R01/raw" \
  --source-report docs/quality/qiguang-expressions-c03-r01-2026-11-25.json \
  --output-dir "$QIGUANG_HALFBODY"
```

若只复现 E02 首样，使用另一新输出目录并显式加 `--only-e02`。首样源目录可以只放 C03 原件的字节相同副本，但 basename 必须是报告中的 `qiguang-c03-r01-e02-raw.png`：

```sh
node "$QIGUANG_DELIVERY/tools/derive-halfbody.cjs" \
  --source-dir "$QIGUANG_E02_SOURCE" \
  --source-report docs/quality/qiguang-expressions-c03-r01-2026-11-25.json \
  --output-dir "$QIGUANG_E02_SAMPLE" --only-e02
```

工具拒绝符号链接、仓库内素材源目录/输出目录和非空输出；输入 SHA/尺寸不符或默认模式缺件时，在写输出之前失败。`--source-report` 则指向 Git 仓库内的最新 R01 JSON。核对其实际输出完成以下工作：

1. 读取对应 E01–E08 已验收原件并复核输入摘要；按确认的同一个矩形逐行复制完整 RGBA 像素。
2. 不修改父图，不重绘脸部，不做按 alpha 的裁紧、单张居中、缩放、补画或 3:4 补边。输出保留确认后的原生画幅。
3. 完整组命名为 `qiguang-c03-r01-halfbody-e01.png` 至 `...-e08.png`。输出到仓库外的新目录；与首包 E02 首样重名时保留首样，另生成到新目录并比较，不覆盖已有证据。
4. 回读每个输出 PNG，验证其 RGBA 与父图相同矩形逐字节一致；复算父图处理前后摘要，验证未变。文件、像素摘要和处理结果逐张写入派生 manifest。
5. 装配 `qiguang-c03-r01-halfbody-sheet-4x2.png`。按当前首样视窗每格 1086 × 1024，整表 **4344 × 2048**；按 E01–E04 / E05–E08 逐行像素复制，不加标签、间隔、边框或页脚。回读核对八格 RGBA 与对应半身单件一致。

工具输出目录中的 `manifest.json` 记录父图文件名/SHA、源尺寸、`crop_rect_px` 与坐标定义、输出尺寸/字节数/SHA/RGBA 摘要、相应矩形像素相同结果、父图未变结果、实际库版本和脚本摘要。完整模式须为 `complete_8`、`expression_count=8`、未交付表情为空且具有八格表；首样模式为 `partial_e02`、`expression_count=1`，不能用于宣称整组完成。该记录是制作证据，不是生产安装 manifest 或接口字段。

图稿以完整源画布 `contain` 到预览舞台。1086 × 1024 半身在 3:4 舞台中有上下留白；保持原比例，不拉伸它来匹配 186 × 248 的舞台标签。

### 3. 真实网页取证

使用当前 PR 的已提交版本取证，记录实际执行的完整 SHA；若源码含未提交改动，先如实保存其状态/摘要，正式证据需回到清晰可追溯的提交。把以下变量设置为本机实际仓库外路径：

- `QIGUANG_DELIVERY`：本阶段交付解压目录，包含正面和新增侧背。
- `QIGUANG_HALFBODY`：确认视窗后统一导出的半身目录，包含纯图八格表。
- `QIGUANG_REVIEW`：本次新的网页证据根目录；下列子目录须不存在或为空。
- `QIGUANG_CHECK_EVIDENCE`：最终本地门禁证据父目录。

在仓库根运行侧、背单图捕获：

```sh
mkdir -p "$QIGUANG_REVIEW"

node spikes/avatar/art-preview/capture-review.cjs \
  --image "$QIGUANG_DELIVERY/raw/qiguang-c03-r01-left-profile-e02.png" \
  --output-dir "$QIGUANG_REVIEW/left-profile" --with-guides

node spikes/avatar/art-preview/capture-review.cjs \
  --image "$QIGUANG_DELIVERY/raw/qiguang-c03-r01-back.png" \
  --output-dir "$QIGUANG_REVIEW/back" --with-guides
```

每张应有 **8 组主视图 + 2 组参考线**。已确认首样若需独立补证，可对半身 E02 使用相同 `single` 命令和新的 `halfbody-e02-candidate` 目录；首样记录与最终八格记录分开。

半身八格使用已有可选布局：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$QIGUANG_HALFBODY/qiguang-c03-r01-halfbody-sheet-4x2.png" \
  --output-dir "$QIGUANG_REVIEW/halfbody-sheet" \
  --layout sheet-4x2 --with-guides
```

应得到 **64 组主视图 + 16 组辅助视图**，每组同时保留原始舞台 PNG 和真实 UI JSON。核对：

- `status=complete`、`browser_closed=true`，页面错误/外部请求为 0；失败目录保留，重跑使用新目录。
- 侧背输入和每格半身均与交付摘要、确认的实际尺寸一致；半身顺序为 `smile/calm/surprise/shy/pout/laugh/serious/sad`，`expression_index` 和 `source_frame` 与行优先格位对应。
- 舞台是 186 × 248 / 372 × 496 **CSS px**，DPR=1；半身整格保留原生比例。导出的源尺寸不能被舞台尺寸替代。
- PNG 实际宽高与 manifest 的整数外包围相同，每轴取整差按记录为 0 或 1 px。保留原始截图，不裁改/重采样来凑整。
- 逐份核对 PNG、UI JSON、输入、manifest 的 SHA/字节数，确认取证期间输入和工具源码未变。

使用本机已有的锁定 Playwright 依赖与 Chromium；缺依赖时按 art-preview README 和本地检查脚本准备，不启用 Actions。默认临时目录不可写时使用本机可写的 `TMPDIR`，不更改系统权限。

### 4. 原画目视与同一舞台切换

先看 186 × 248 CSS px，再看放大档；侧背及半身分别核对浅、深、灰、棋盘，离线合成复杂背景作为独立补充。

- 正侧背：C03 同人身份与短发、衣装、整体尺度；左侧近镜关系；纯背朝向；配饰和腿带按自身左右追溯；头顶、双脚、脚底位置及透明边缘。
- 半身：八张脸分别对应已验收 R01，完整翘发/星饰、统一肩线/眼线和脸部基准；腰部下缘截断是否合理；同一裁切参数下有无不必要的偏移。
- 参考线：侧背用于完整轮廓与脚底比较；半身的脚底辅助线不作为落脚要求，另记录实际眼线、肩线和固定裁切。
- 同一网页舞台先完成正面 → 左侧面 → 纯背面 → 正面，保存各步来源和实际导出。重点同时观察躯干、站立中心、头部轮廓与脚部，不只比较鞋底包围盒。
- 在同一网页舞台通过实际导入/选择完成全身 E02 → 半身 E02 → 全身 E02。记录各步来源和导出设置，区分模式转换的预期留白/位置变化与非预期跳变；此操作不宣称主应用已经新增半身模式。
- 在半身表内静止选择 E02 → E01 → E06、E02 → E07、E03 → E08，再顺序查看八格并返回 E02。记录实际顺序、源格位、截图和结论，不用并排图代替连续切换证据。

逐件填写 ART-QA-01、02、03 的静态位置部分、04、05、14、15。发现问题时指出具体文件、区域、背景、尺度及截图；保留原稿，按[绘图与回传](../README.md#绘图与回传)安排返修。工具执行成功、像素复制正确与美术通过分别写，不自动沿用 R01 全身或 DeepSeek 的结论。

本轮离线观察给出以下本机关注点：正面/侧面/背面的鞋底区域 x 中心约为 552.5 / 479.5 / 543 源 px，侧面对正面相差 73 源 px、约 12.5 小档 CSS px。该数值包含侧面鞋尖投影，不能直接判定整个人平移；结合上述正 → 侧 → 背 → 正操作观察躯干与站立中心。背面脚底约 y=1318，正面/侧面约 y=1323；背面头发和饰品包围盒约比正面窄 9.5%。按实际显示判断，不自动平移/拉伸来抹平差异，也不改已验收 C03。

半身原生画幅的 `contain` 居中会使小档眼线比全身自然下移约 36.3 CSS px，这是当前展示构图；请核对实际模式转换，并与半身八张内部的额外漂移区别记录。以上局部观察不是新原画正式验收通过结论。

### 5. 回写、门禁与完成条件

在本阶段报告/机器记录中回写：实际交付文件、正面字节保留、侧背生成/修订链、半身首样裁切决定、完整八张派生与组表验证、真实网页证据及逐件目视结论。更新制作 brief、相关导航和 Issue #73 的实际状态；#61/#69 继续保持已完成。仓库不提交 PNG、PDF、ZIP、含角色截图或机器私有路径。

工程范围保持为本阶段素材交付说明、派生记录和验收文档，不为制作新素材扩展工具/映射/接口。若执行发现具体工具缺陷，先记录可复现证据与影响，再处理必要修复，不新增无关能力。

开发中可按需要运行：

```sh
python3 scripts/local_checks.py art-preview --output-parent "$QIGUANG_CHECK_EVIDENCE"
```

全部文档与适用修订提交后，在**最终干净 PR head**执行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 scripts/local_checks.py --output-parent "$QIGUANG_CHECK_EVIDENCE"
```

`contracts`、`synthetic`、`art-preview`、`native-workshop` 四组必须为 0，`clean_commit: true`，实际被测 SHA 与最终 PR head 一致。将最终 SHA、平台、四组退出码、summary 摘要、网页取证提交及仓库外证据索引写到 PR。后续提交改变 head 时重新核验，不沿用旧 head 的总通过结论；保留每次历史网页证据的原始 SHA，相关捕获行为改变时补验受影响场景。

完整素材交付、首样裁切确认、统一八张派生、真实网页与目视检查、最终四组门禁及审查全部完成后，才按既有授权处理合并和 #73 完成状态。缺少原件、整组半身、真实取证或必需检查时保持开放，明确已完成项和下一交付；不因计划 PR 或首样可见就提前收尾。静态素材本身不额外要求 30 分钟常驻，既有 `native-workshop` 门禁照常运行；未来涉及原生常驻仍执行 1800 秒标准。

### 6. 最终回报格式

1. PR URL、最新 main、最终被测 head、合并状态、工作树前后状态；Issue #73 保持开放或完成的依据。
2. R01 父图/ZIP 核验结果、正面与 C03 字节相同确认、侧背实际尺寸/字节数/SHA 和修订链。
3. 分别回报半身首样离线构图、整组派生和实际网页审阅状态；准确矩形、决定依据、8 个父图到输出的对应关系、像素相同与父图未变结果、派生脚本摘要。
4. 半身表实际尺寸/摘要、8 格像素一致结果；本阶段交付包及完整文件清单摘要。
5. 侧背各 8+2、半身 64+16 的实际输出数量、原始截图与 UI JSON 摘要；系统/Node/Playwright/Chromium、DPR、CSS/PNG 尺寸口径。
6. 正侧背逐件观察、半身 E01–E08 逐表情观察、同一舞台构图与表情切换结论、具体返工项。
7. 四组退出码、`clean_commit`、summary SHA、取证提交与证据索引；已完成、未完成和下一交付。

本任务的参数和命令属于执行要求；新素材的摘要、截图数量、目视通过和测试通过均以实际结果填写。
