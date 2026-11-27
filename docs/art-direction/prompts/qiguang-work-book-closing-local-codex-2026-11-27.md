# 本地 Codex 阶段任务 · ART-W04 WP04 合书中间姿势

2026-11-27 · [Issue #118](https://github.com/lgw2023/U-AETHERIA/issues/118) · [制作 brief](../qiguang-work-book-closing-production-brief.md)。

## 可直接粘贴的简版

```text
继续 U-AETHERIA ART-W04 的 WP04 合书中间姿势制作准备。先读最新 AGENTS.md、CONTRIBUTING.md、WP04 brief 和本任务，核对最新 main；当前制作基线为 e3e9b7ecfe69a2aac95cdcdefcf70214c37397a7，保留后续更新。

现在先找到本机已验收的 qiguang-work-book-close-c03-r01-2026-11-27.zip，重核 14,516,990 bytes、SHA-256 9b0620550bab5ec6ae9b73cec4c86f8152175236503069120111b271bc1d53d2、CRC 和31件清单，确认包内 WP01/WP03 为已验收原件。放到仓库外便于上传的位置，给出路径、字节数和摘要；也可提供两张原 PNG，请用户附到当前 ChatGPT 会话。WP04 尚未生成，不重画旧端点，不提前填写新图验收结果。

WP03 已随 PR #116 合并，Issue #114 已 Completed。受测 head 94bf1196519f4679b9d709b018ff8d4a529f9fd1 的最终四组全部为0，受测树与合并树一致；本机交接回执记录原生合成播放125.9秒。保留原画34对/8次返回零差及最终门禁结论。WP04 使用现有 Issue #118 和 Draft PR #119 继续推进。

收到 ChatGPT 的 WP04 新包后，再执行原件/15板核验、single页面34对真实PNG/UI JSON、8次返回零差、两档浅深底4条 WP01→WP04→WP03 顺序观察，以及导入/失败保留/减少动态/真实重载/关页清理。回写实际报告并DCO提交，在当前账户可写的独立干净检出执行完整 python3 scripts/local_checks.py。GitHub Actions保持关闭；核对最终head及全部必需结果后再合并。
```

## 1. 输入与必读

必读 `AGENTS.md`、`CONTRIBUTING.md`、`docs/delivery/ci-cd.md`、本阶段 brief、`spikes/avatar/art-preview/README.md`，以及 [WP01](../../quality/qiguang-work-book-c03-r01-2026-11-27.md)、[WP02](../../quality/qiguang-work-reading-c03-r01-2026-11-27.md) 和 [WP03 受验报告](../../quality/qiguang-work-book-close-c03-r01-2026-11-27.md)及 [#116 最终合并回执](https://github.com/lgw2023/U-AETHERIA/pull/116)。

| 输入 | bytes | SHA-256 |
|---|---:|---|
| `qiguang-work-book-c03-wp01-hold-e02-raw.png` | 1,049,694 | `0a3fd9c2e9f535fac397845efc3467afed63165fad4f68466703f3021039d3c7` |
| `qiguang-work-book-close-c03-wp03-closed-raw.png` | 1,022,614 | `8fdd0fe2888ed951572f70214b1b83ddbbc43373c12575c4cb4b2d542ce0104c` |

两件应完整解码为 1086×1448、RGBA8。当前 ChatGPT 工作区缺少两图，第一阶段交付是找回并回传输入；第二阶段待 WP04 实际到场后执行。WP04 为窄 V 合拢、开始换握的一张静态候选，沿用现有 `single` 页面及映射；原件、运行时、DeepSeek、C03/R02、W06/W07 与主线后续成果保持既有结论。

## 2. 现在执行：回传原件

1. 核对 main、#119 和 #118 最新状态，记录 SHA；当前基线为 `e3e9b7ecfe69a2aac95cdcdefcf70214c37397a7`，WP03 已完成合并。使用当前账户可写的独立检出，保留原工作树。
2. 在已登记的仓库外目录定位 WP03 原 ZIP，校验大小、摘要、CRC、31 件清单与包内验包器。实际打开 WP01/WP03 整图及手书局部，保存实际核验命令与结果。
3. 原字节复制 ZIP 或两张 PNG 至便于上传的仓库外目录，回报确切路径、大小、SHA 与解码尺寸。当前无需重做旧图全量网页捕获。
4. 将输入核验与可上传文件回写 #118/#119。WP04 原图到场后再进入下一节；WP03 原画和最终四组验收继续作为已完成基线。

## 3. 收到 WP04 后：原画与网页验收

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

**第一阶段：** 最新 main、#119 head 与 #118/#119 状态；原包与两 PNG 路径、大小、SHA；CRC/清单/解码结果；可直接上传的文件。

**第二阶段：** 最终受验 SHA；三原图/ZIP 摘要与验包；15 板和 34 对实收数；8 次切入/返回差异；4 条顺序观察；手书与头脚结论；生命周期和失败批次；最终四组/summary 摘要；PR、Issue 和合并树。未执行项保持待验，不把旧端点或合成检查计为新图验收。
