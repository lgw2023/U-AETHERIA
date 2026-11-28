# 本地 Codex 阶段任务 · ART-W04 WP04 合书中间姿势

更新：2026-11-28 · [Issue #118](https://github.com/lgw2023/U-AETHERIA/issues/118) · [制作 brief](../qiguang-work-book-closing-production-brief.md) · [阶段记录](../../quality/qiguang-work-book-closing-c03-r01-2026-11-28.md)。

## 可直接粘贴的简版

```text
继续 U-AETHERIA ART-W04 WP04 合书中间姿势的本机验包与原画审阅。先读最新 AGENTS.md、CONTRIBUTING.md、WP04 brief、本任务与阶段报告，核对 main、Issue #118 和 Draft PR #119；本轮主线基线为 860badfa4aa1ed76aeb9978c120b633a0e0965cb，已含 A13，保留后续更新及全部旧成果。

WP01/WP03 原件已从附件核验收齐，WP04 一次生成返回一张候选，离线结果见本轮包和阶段报告。现在接收 qiguang-work-book-closing-c03-r01-2026-11-28.zip（14,482,469 bytes，SHA-256 bc0252fe2740c789ed213a950758a19abcbd39d2a5da1d6c172d9b7f468ac757），核验 CRC、逐件清单、来源和完整 PNG 解码。WP04 为 qiguang-work-book-closing-c03-wp04-mid-raw.png（1,043,555 bytes，SHA-256 bd1380cf6267ad184ba9e83f1d43de60d0f7ccd50d05d84eb6b862b44389d61b）；WP01/WP03 必须命中任务中的旧原件摘要。原图、截图和机器证据留仓库外。

查看三张原件和15张离线板，核对三格表像素、窄V页口、同书体积、左指换握接触、右掌托底、短袖/腕饰与头脚。现有single页面收34对真实PNG/UI JSON：WP04两档四底及浅底参考线10对；WP01→WP04→WP01和WP03→WP04→WP03各12对。8次切入确有变化、8次返回逐像素恢复；两档浅深底实际点选WP01→WP04→WP03，另存4条顺序观察和真实事件，默认复用34对画面，不冒记动画实播。

完成导入、坏图保留来源及像素、减少动态、真实重载回空台与关页清理。回写阶段MD/JSON、brief、必要导航与#118/#119，DCO提交后在当前账户可写的独立干净检出运行完整 python3 scripts/local_checks.py（REDOCLY_TELEMETRY=off、REDOCLY_SUPPRESS_NOTIFICATIONS=true），记录真实SHA、平台、四组退出码、clean_commit和summary摘要。

WP03已随#116合并且#114 Completed，旧34对/8次恢复与最终四组通过继续有效；A13与主线后续成果保留。本轮原画和最终四组结果必须绑定实际最终head，通过适用专项与全部必需门禁后才合并核树并收尾。GitHub Actions保持关闭，本阶段没有新的1800秒常驻计划。
```

## 1. 输入与必读

必读 `AGENTS.md`、`CONTRIBUTING.md`、`docs/delivery/ci-cd.md`、本阶段 brief、`spikes/avatar/art-preview/README.md`，以及 [WP01](../../quality/qiguang-work-book-c03-r01-2026-11-27.md)、[WP02](../../quality/qiguang-work-reading-c03-r01-2026-11-27.md) 和 [WP03 受验报告](../../quality/qiguang-work-book-close-c03-r01-2026-11-27.md)及 [#116 最终合并回执](https://github.com/lgw2023/U-AETHERIA/pull/116)。

| 输入 | bytes | SHA-256 |
|---|---:|---|
| `qiguang-work-book-c03-wp01-hold-e02-raw.png` | 1,049,694 | `0a3fd9c2e9f535fac397845efc3467afed63165fad4f68466703f3021039d3c7` |
| `qiguang-work-book-close-c03-wp03-closed-raw.png` | 1,022,614 | `8fdd0fe2888ed951572f70214b1b83ddbbc43373c12575c4cb4b2d542ce0104c` |

两件已从本次附件收到并完整解码为 1086×1448、RGBA8；前序原包的 CRC、31/31 件大小及摘要通过。WP04 已完成一次生成并返回一张窄 V 合拢、开始换握的静态候选，当前离线审阅和封包状态以[阶段 MD/JSON](../../quality/qiguang-work-book-closing-c03-r01-2026-11-28.md)为准。本机接收新包后开始专项，沿用现有 `single` 页面及映射；运行时、DeepSeek、C03/R02、W06/W07、A13 和主线后续成果保持既有结论。

| 新交付 | bytes | SHA-256 |
|---|---:|---|
| `qiguang-work-book-closing-c03-wp04-mid-raw.png` | 1,043,555 | `bd1380cf6267ad184ba9e83f1d43de60d0f7ccd50d05d84eb6b862b44389d61b` |
| `qiguang-work-book-closing-c03-r01-2026-11-28.zip` | 14,482,469 | `bc0252fe2740c789ed213a950758a19abcbd39d2a5da1d6c172d9b7f468ac757` |

## 2. 接收 WP04 新包

1. 核对最新 main、#119 与 #118，记录实际 SHA；本轮主线基线为 `860badfa4aa1ed76aeb9978c120b633a0e0965cb`，包含 WP03、A12 和 A13。使用当前账户可写的独立检出，保留原工作树；准备 head `629c1fec590c1b9a7546ffe363ac65ff70c97d12` 不充当本轮受验提交。
2. 在仓库外接收上表新 ZIP，先核大小和摘要，再核 CRC、逐件清单、来源绑定与 PNG 完整解码。按包内 README 的实际参数运行测量/验包器，保存命令、退出码和输出；新包条目数量按清单实测。
3. WP01/WP03 原件必须逐字节命中旧摘要；WP04 使用真实大小、SHA、尺寸和 alpha 数据。保留完整画布，不裁紧、自动对齐、重采样或重编码。
4. 实际查看三原件与 15 板，逐项登记离线结果；随后执行下一节网页专项。已有离线结论作为来源，不代填本机观察或新图工程通过状态。

## 3. 原画与网页验收

先验新包 CRC、清单、来源绑定和 PNG 完整解码。旧两件仍须命中上表摘要；新图使用真实大小与 SHA。按新包 README 的实际参数运行测量/出板/验包器，保存命令和结果。

实际看新原图与 15 板，核对三格表 3/3 格像素、窄 V 页口、同书尺寸、金脊侧别、左指换握接触、右掌托底、短袖/裸臂/腕饰、E02 与头脚位置。工具测量与实际目视分别登记。

| single 页面场景 | 真实 PNG/UI JSON | 核对重点 |
|---|---:|---|
| WP04 两档四底及浅底参考线 | 10 对 | 新姿势、透明边缘、参考线与全幅来源 |
| WP01→WP04→WP01，两档浅深底各一轮 | 12 对 | 4 次切入变化、4 次返回逐像素相同 |
| WP03→WP04→WP03，两档浅深底各一轮 | 12 对 | 4 次切入变化、4 次返回逐像素相同 |

相同四种舞台条件下，另实际点选 WP01→WP04→WP03，保存 4 条顺序目视记录和真实事件导出。默认复用 34 对中的三图作并排，追加证据另计；不把静态顺序点选记作动画实播。

使用 186×248 / 372×496 CSS px、DPR 1、100% 缩放，保留整数外包围的原始截图；JSON 必须从真实页面导出，核对源矩形 `[0,0,1086,1448]`。失败批次与正式计数分开。完成导入、坏图后保留确认来源/像素、减少动态、真实重载回空台和真实关页，记录 URL、应用定时器、待执行动画帧、运行动画、页面错误、外部请求与退出结果。

回写阶段 MD/JSON、brief、必要导航与 #118/#119；私有原画、截图和机器路径保存在仓库外。保留主线中 WP03 的原画、最终四组和合并树回执。

## 4. 命令与完成条件

仓库根目录的静态捕获命令如下；变量指向实际仓库外文件及新建/空输出目录：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$WP04_ARTWORK_PNG" --output-dir "$WP04_STATIC_EVIDENCE" \
  --layout single --with-guides
```

报告完成并 DCO 提交后，在最终干净 head 执行：

```sh
git diff --check
git diff --check origin/main...HEAD
python3 -B spikes/avatar/public_guard.py
REDOCLY_TELEMETRY=off REDOCLY_SUPPRESS_NOTIFICATIONS=true \
  python3 scripts/local_checks.py --output-parent "$WP04_CHECK_EVIDENCE"
```

记录起止 SHA、平台、`clean_commit`、四组退出码与 summary 摘要。按当前 AGENTS 要求，最终 head 的必需门禁和适用专项通过后再合并，核对远端 head、主线更新、合并树和 Issue。Actions 保持关闭；既有短驻留按实际秒数记证，本阶段没有新的 1800 秒常驻计划。

## 5. 回报格式

**接收与原画：** 最新 main、#119 head 与 #118/#119 状态；新 ZIP 和三原图的实际路径、大小、SHA、CRC/清单/解码结果；15 板逐项目视；34 对实收数、8 次切入/返回差异、4 条顺序观察；手书与头脚结论；生命周期和失败批次。

**最终工程：** 最终受验 SHA 与 tree、实际平台、`clean_commit`、完整四组退出码、summary 摘要、PR head、合并树及 Issue 收尾结果。未执行项保持待验，不把旧端点、离线板或合成检查计为本轮新图网页验收。
