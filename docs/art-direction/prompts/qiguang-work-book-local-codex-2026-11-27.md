# ART-W04 · 栖光工作装持书 WP01 本地 Codex 任务

**日期：** 2026-11-27 · **Issue：** [#109](https://github.com/lgw2023/U-AETHERIA/issues/109)。

**WP01 第一稿与 13 张离线板已核验并完成初审，无阻断返修，现交本机审阅；用户上传的 P04 参考已在包内，不再要求回传附件。** 上传副本与历史 P04 的文件摘要不同，像素关系待本机比较。网页专项尚未执行；收到候选包后依次执行任务 A、B。当前状态和实际证据见[阶段记录](../../quality/qiguang-work-book-c03-r01-2026-11-27.md)，制作要求见[brief](../qiguang-work-book-production-brief.md)。

## 当前可直接粘贴的简版

```text
请接手 U-AETHERIA Issue #109 / ART-W04 工作装持书 WP01 的本机原画验收。先读最新 AGENTS.md、CONTRIBUTING.md 和 docs/art-direction/prompts/qiguang-work-book-local-codex-2026-11-27.md；main 制作基线为 0e459a69de5452f13c2673d3bf44df617a190cb2，保留 W01 #107/#105、A11 和后续成果。收到 qiguang-work-book-c03-r01-2026-11-27.zip 后先做 ZIP CRC、逐件清单及包内验包器检查，完整解码三份 PNG，并区分 raw/ 的 W01 原件、WP01 候选和 references/ 的 P04 上传参考。

P04 已上传，不需要再次回传。上传参考是 1,298,463 bytes、SHA-256 fd91ae1f773e1cbeed70b00b57be07b1fabf0da5cb29948b49b89462433ec773；历史已验收 P04 是 1,094,493 bytes、SHA-256 6f92e596c5d9804dea592ac2154822a913cd96d6528047f4c6f2145affcc9646。仅在已登记的 R02 raw、W06 原件目录或历史包定位后者，用包内 compare-p04-reference.py 做完整 RGBA 像素比较；相同记录编码／容器差异并保留两套摘要，不同则如实记录并审阅书与手的实际差异。不要覆盖历史原件。

用既有单图入口完成 WP01 两档四背景和参考线 10 对、W01→WP01→W01 四轮 12 对、P04 上传参考与 WP01 同台对照 8 对，计划共 30 对真实 PNG/UI JSON。重点实看 E02 身份、短袖与前臂、托手和书脊遮挡、头脚构图；保留原尺寸截图与真实页面导出。修复阻断项、回写 MD/JSON/brief/导航和 Issue/PR，完成 DCO 提交，再在最终干净 head 完整执行四组本地门禁；受测 head 与 PR head 一致后按既有授权合并。GitHub Actions 保持关闭，不新增运行时映射，不把单姿势审阅计为连续动作或新 30 分钟常驻。
```

## 1. 目标、基线与必读资料

首张工作装持书图以已验收 W01 的身份、衣装和落点为基准，以用户上传 P04 的书形、托手和书脊关系为生成参考。W01、上传参考和新候选分开登记；本机以历史 P04 原件核对参考副本，再完成实际网页审阅。

启动 main 为 `0e459a69de5452f13c2673d3bf44df617a190cb2`，已包含 W01 验收和 A11；收到参考后的制作准备从工作分支 `3818f95563c974b984fce3378d74a07977cf9de7` 继续。读取最新远端并保留后续成果，素材和证据使用当前登录账户可写的仓库外目录。

必读：

- `AGENTS.md`、`CONTRIBUTING.md`、[本地门禁](../../delivery/ci-cd.md)。
- [本轮 brief](../qiguang-work-book-production-brief.md)、[外观总览](../README.md)、[交付计划](../delivery-plan.md)、[衣装体系](../outfit-system.md)、[Q 版规格](../chibi-design.md)与[美术质量验收](../asset-quality-standard.md)。
- [W01 已验收报告](../../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)、[C03 原件审阅索引](../qiguang-c03-review-index.json)、[P04 所属关键姿势报告](../../quality/qiguang-keyposes-timing-c03-r01-2026-11-26.md)。

## 任务 A：交付验包与 P04 参考比较

### A1. 验包并确认三份输入

交付包为 `qiguang-work-book-c03-r01-2026-11-27.zip`。在仓库外解包，核 ZIP CRC、清单所列每件文件的大小与 SHA-256，再执行包内 README 指定的验包器。保存工具的实际退出码和 JSON 回执，不能以离线审阅板代替这一步。

| 包内输入 | 身份与预期 |
|---|---|
| `raw/qiguang-work-outfit-c03-e02-w01-raw.png` | 已验收 W01；1,029,511 bytes；SHA-256 `050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb` |
| `references/qiguang-c03-p04-chat-reference.png` | 用户上传的 P04 视觉参考副本；1,298,463 bytes；SHA-256 `fd91ae1f773e1cbeed70b00b57be07b1fabf0da5cb29948b49b89462433ec773` |
| `raw/qiguang-work-book-c03-wp01-hold-e02-raw.png` | 本轮 WP01 第一稿；1,049,694 bytes；SHA-256 `0a3fd9c2e9f535fac397845efc3467afed63165fad4f68466703f3021039d3c7` |

三图均须完整解码为 1086×1448、8-bit RGBA；核验前后原文件字节保持不变。三列对照板按清单核对各格与对应源图区域，但不得将板中裁图替代原始 PNG。

离线材料计 13 张 PNG：无标签三图表 1 张、两档四背景 8 张、浅底参考线 2 张、手袖书局部浅／深 2 张。三图表为 3258×1448、4,053,924 bytes，SHA-256 `dbc1f3dbd4a91e5e8f9cda59fe2120b6a834ffab9f04645d53d23b91c44e64bc`，制作侧核对 3/3 格与源图 RGBA 相同。制作侧 `--art-only` 已退出 0，本机继续进行下述完整验包和真实网页审阅。

`ART_W04_BOOK_ZIP` 指向收到的 ZIP；`ART_W04_BOOK_PACKAGE` 指向解包目录；`ART_W04_BOOK_EVIDENCE` 为已创建、当前账户可写的仓库外新证据目录。执行：

```sh
python3 -m zipfile -t "$ART_W04_BOOK_ZIP"
python3 "$ART_W04_BOOK_PACKAGE/tools/verify-package.py" "$ART_W04_BOOK_PACKAGE" \
  > "$ART_W04_BOOK_EVIDENCE/package-verification.json"
```

正式验包使用完整模式，覆盖 `FILE-MANIFEST.json`、三份源 PNG、离线板摘要及三列原图表逐格 RGBA。`--art-only` 仅用于制作过程中清单尚未封装的检查，不能作为本机完整验包结论。

### A2. 区分上传参考与历史原件

历史已验收 P04 为 `qiguang-c03-keyposes-r01-p04-wait-e02.png`，1,094,493 bytes，SHA-256 `6f92e596c5d9804dea592ac2154822a913cd96d6528047f4c6f2145affcc9646`。索引语义 ID 是 `keypose.P04`，来源 JSON 字段为 `/file_audit/snapshot/assets/4`。上传参考已收到并完整解码，但不符合这一原件的字节身份。

仅在已登记的 R02 `raw/`、W06 已验收原件目录或历史交付 ZIP 中定位历史 P04。若 W06 使用别名，按摘要确认；仅扫描这些素材目录，不全盘寻找私人文件。ZIP 内提取时核 CRC、保留成员原始字节。此任务无需六张 `keyposes` 全组，也不需要 B06。

令 `ART_W04_P04_ACCEPTED` 指向已定位的历史原件。包内 `tools/compare-p04-reference.py` 核对历史与上传两份文件身份，再做只读完整 RGBA 逐像素比较：

```sh
python3 "$ART_W04_BOOK_PACKAGE/tools/compare-p04-reference.py" \
  "$ART_W04_P04_ACCEPTED" --root "$ART_W04_BOOK_PACKAGE" \
  > "$ART_W04_BOOK_EVIDENCE/p04-reference-comparison.json"
```

退出 `0` 表示像素相同，`1` 表示像素不同且测量已输出，`2` 表示输入读取失败、身份或格式不符。退出 `1` 进入下述差异审阅流程，不改写原件以追求退出 `0`。保留真实 JSON，其中记录双方大小与 SHA-256、像素差数、差异外包围、最大通道差及原文件字节未改检查：

- **像素相同：** 记录“文件字节不同、完整 RGBA 像素相同”，归为编码／容器层差异；保留两套原始摘要，不将上传副本登记成原件同字节。
- **像素不同：** 按实际差异审阅书形、托手和遮挡，必要时追加历史原件与候选的同台观察。将这作为正常的参考差异审阅，记录对本轮姿势结论的影响，不重编码覆盖历史原件。
- **历史原件未定位：** 记录已核素材目录及像素比较未执行，继续其他适用检查；回报未完成项，不宣称两图像素一致。

上传参考继续留在 `references/`。私有回执可记录实际机器路径，公开文档只登记来源类别、相对路径、摘要和比较结论。

### A3. 此项完成条件

交付包核验通过，三份图片身份可追溯，历史 P04 与上传参考的像素关系有真实回执，相关视觉差异已记录。无需再次上传现有参考图。仅完成验包或参考比较时，不关闭 #109；继续以下候选专项。

## 任务 B：收到 WP01 候选后再执行

### B1. 输入与静态专项

先读取实际交付清单，核对 W01 原件、P04 上传参考、WP01 候选的文件名、字节、摘要、完整画布及解码。WP01 的输入、摘要和选稿身份须与任务 A 一致。

复用现有 `index.html` single 入口。从仓库根执行候选捕获，`ART_W04_WP01_SOURCE` 指向最终候选原图，输出为仓库外新目录：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$ART_W04_WP01_SOURCE" \
  --output-dir "$ART_W04_BOOK_EVIDENCE/wp01-static" \
  --layout single --with-guides
```

WP01 按两档四背景 8 对与浅底参考线 2 对，计划捕获 10 对真实 PNG/UI JSON。逐张实看同角色身份、E02、短袖端口、前臂／腕饰、托手与书脊遮挡、深底边缘和脚底。三图并排板仅作离线对照，不按固定 4×2 表情表导入。

### B2. 同舞台比较

两档 × 浅／深背景合计 4 轮（每种组合 1 轮）W01→WP01→W01，每轮三步保存真实 UI JSON 和原尺寸截图，共计划 12 对；核对返回 W01 与同页同档首张截图像素一致。再在两档浅／深底分别点选 P04 上传参考与 WP01，计划 8 对，核对书形、书位、手与书的接触关系及衣装变化。连同 B1 的 10 对，计划总计 30 对。历史 P04 的像素对比独立记证；必要时增加的原件目视对照与补拍按实际数量回写。

两档为 186×248、372×496 CSS px，记录真实 DPR、缩放和截图整数外包围。single 导出 `expression: null`、`source.expressionOrder: null`，`source.frame` 是完整原图；E02 由原画确认，保留真实 JSON。静态姿势的往返不记为连续取放书动画。

观察头顶、脸宽与双靴，量化候选相对 W01 的差异。交付测得 `alpha≥128` 半开外包围为 W01 `[142,79,945,1323]`、WP01 `[142,78,945,1324]`，左右靴底均比 W01 低 1 个源像素；本机复核并分别记录边界测量与实际舞台观察。书宽、开合和托手侧别依据实际 P04 参考及历史原件比较记录，不能用提示词代替结果。记录静态导入、减少动态、失败保留、真实重载和关页清理；原图、UI JSON、截图和观察分别保存。页面错误与外部请求按实测填写。

### B3. 回写与合并

将实际输入、原画观察、截图和 UI JSON 数量、局部遮挡与落点测量、修订结论写入 `docs/quality/qiguang-work-book-c03-r01-2026-11-27.md` 及同名 JSON，更新 brief、制作导航与 #109。私有 PNG、截图及绝对路径留仓库外。完成此静态姿势不会自动完成工作装表情、取放书过渡、分层或生产接入。

修复阻断项并完成 DCO 提交后，在最终干净 head 执行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 scripts/local_checks.py --output-parent "$ART_W04_BOOK_EVIDENCE/checks"
```

记录 `contracts / synthetic / art-preview / native-workshop` 四组退出码、实际平台、运行前后 SHA、`clean_commit`、证据位置和 `summary.json` 摘要。适用原画专项及最终四组均通过、PR head 与受测 SHA 一致后，按既有授权合并并关闭 #109，核对合并树与受测树相同。GitHub Actions 保持关闭；本切片不安排新的 1800 秒常驻。

任务 B 回报：启动／取证／受测／合并 SHA，ZIP 与三图输入摘要，P04 上传参考／历史原件的文件身份和像素比较结果，原画观察和实际证据数量，手袖书遮挡结论，控制与退出，四组结果及下一项工作装制作。尚未执行的项目继续如实保留状态。
