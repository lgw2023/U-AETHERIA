# 栖光 C03 书本下沿出入中间图 R01 制作与复核

**日期：** 2026-11-26 · **Issue：** [#86](https://github.com/lgw2023/U-AETHERIA/issues/86)。

**状态：** 十六原图、同尺度表及 192 格离线技术核验/实际目视完成；工作树 16 逻辑＋3 源码 VM 通过。23 组浏览器、160 对网页静态、正常速度实播与最终四组待本机；以 Draft PR 交付，待本机复核，Issue 开放。

**启动 main：** `4dd28ec601bede9627ae1b2d44e555b3e9c95696` · **分支：** `art/qiguang-book-boundary-20261126`。

**入口：** [制作 brief](../art-direction/qiguang-book-boundary-production-brief.md)、[实际 ImageGen 追溯](../art-direction/prompts/qiguang-book-boundary-imagegen-2026-11-26.md)、[本地 Codex 简版/完整任务](../art-direction/prompts/qiguang-book-boundary-local-codex-2026-11-26.md)、[机器记录](qiguang-book-boundary-c03-r01-2026-11-26.json)。

## 1. 已完成基线

PR #84 已合并，#83 Completed。受测 head `0dbf5c76cb9bad8dbb785a23e164097854fc559b` 已整合 A7 后的 `d8b6df542f8b617c0cb6f4842ebf4328ee185fd2`，四组本地检查均 0、clean_commit=true。最终 summary SHA-256 为 `595b5e96c65c829443509c4e5ab4cf528c2f780885c07b77d359119b10a1e89c`；原画索引 SHA-256 为 `974a2c15c79b37850d835271681b3a21ece084792f021555cf3dcf841992b4f2`。[原阶段报告](qiguang-book-contact-c03-r01-2026-11-26.md)

上一轮 297 对真实 PNG/UI JSON、48/48 基准像素恢复、40 次中断以及 15 项逻辑/21 组 Chromium 均通过。T01 横移、T06 已离手后回撤和最大 +8 源 px 靴底差异、B04 第五稿下沉保留已接受结论；不将其重开成返修。#61/#69/#73/#77/#81/#83 已完成，A7、DeepSeek 及其他主线成果保留。


## 2. 实际素材与制作链

采用固定审阅舞台的**下沿画外通道，源 y=1448**。书在腿靴前方逐步进出；人物完整，只有书可部分越界。固定 sourceRect `[0,0,1086,1448]`、contain 与锚点，不沿 alpha 重居中。没有新增桌、袋、魔法或递书者，也不声明生产外部道具系统已接入。

十六件最终输入均完整解码为 **1086×1448、8-bit RGBA**。P00/B01/T01/T06/B05 五原件逐字节保留；十一张新图与被选 ImageGen 原始输出逐字节一致。原图未通过缩放、裁切、重居中或 alpha 修补改变。

实际调用 **30 次：U 链 19、D 链 11**。最终选用 U01/6、U02/3、U03/1、U04/1、U05/3、U06/4、D01/3、D02/1、D03/1、D04/1、D05/5。十九弃稿中十一张为错误的 1055×1491 画布，其余八张虽为 1086×1448，但书体、手间隙、服装或位置未采用。两条链保留各自真实顺序，不虚构并行调用的全局次序。

完整原文与来源见实际 ImageGen 追溯及包内 `docs/generation-provenance.json`（78,616 bytes，SHA-256 `1dd6aed04d8b390d099759ea024eb5e5d05e2c6d5bbaff050df3be12aed520a0`）。其中 43 个输入引用和 30 份完整提示词均有摘要；最终派生链所需的未选 U01/3、U05/1 两图以原字节保留在 `generation-inputs/`，不混入最终 raw。

### 2.1 十六件最终原图

下表文件名均位于交付包 `raw/`。五件“原件”沿用既有接受结果；R 表示本轮选用稿次。

| ID / 来源 | 文件名 | bytes | SHA-256 |
|---|---|---:|---|
| B01 / 原件 | `qiguang-c03-book-r01-b01-reach.png` | 1,078,915 | `f0c5ed727deae8aee7beeb5db57086001dcdcbb4e73047ea31af35c58f3ef8b8` |
| U01 / R6 | `qiguang-c03-boundary-r01-u01-enter-tip.png` | 1,100,200 | `4663bb0f5e63688d8735e738c6dd8c3a5b8f6b75e7d96e9c900b78cb14f93555` |
| U02 / R3 | `qiguang-c03-boundary-r01-u02-clear-edge.png` | 1,123,932 | `29245a7bd7fda9eb03f8f28999274624d6cc427057b8f621eba38a86c6b69bc7` |
| U03 / R1 | `qiguang-c03-boundary-r01-u03-rise-boots.png` | 1,091,488 | `03bbaae1869a4f9346372a3b46038e6ac1bf245f02fdda5592f5b530ec0d45d5` |
| U04 / R1 | `qiguang-c03-boundary-r01-u04-rise-shins.png` | 1,092,935 | `96f6c32f2be7317ed4acfaa8359777b3cc2f3792ba9614e1fb415b836c4cd85b` |
| U05 / R3 | `qiguang-c03-boundary-r01-u05-rise-thighs.png` | 1,104,498 | `cd069864ca88fb1b74b843fbee123a9d3b8404e1d712b740e67056fd045f0042` |
| U06 / R4 | `qiguang-c03-boundary-r01-u06-near-palms.png` | 1,101,877 | `555683277a4332473253396506124fcb8e880fd2d6a5fd3dbaa7285d0b694067` |
| T01 / 原件 | `qiguang-c03-contact-r01-t01-approach-gap.png` | 1,121,455 | `834830ef2527398406dff206f611305735c02b772cd7fc0ff14791083a5a083c` |
| T06 / 原件 | `qiguang-c03-contact-r01-t06-fingertip-clear.png` | 1,117,472 | `eaf51ca049cb0768d104419a59cb062211d0ce2ee70107636ed42f7140840e22` |
| D01 / R3 | `qiguang-c03-boundary-r01-d01-descend-thighs.png` | 1,131,134 | `16673d043e1561be9a3022b8224176006bfcd16e6faf3ae623e77a6667e02c91` |
| D02 / R1 | `qiguang-c03-boundary-r01-d02-descend-boots.png` | 1,124,173 | `facb7773ee30b7017c95d49369c6ea0c273ccb815d941bd704b069b747d6ac64` |
| D03 / R1 | `qiguang-c03-boundary-r01-d03-near-edge.png` | 1,148,878 | `1e8873b0013b5dbef7d7172167587525de1408f5871a0d663924bca9724d6b5a` |
| D04 / R1 | `qiguang-c03-boundary-r01-d04-cross-edge.png` | 1,139,729 | `de24d0d83656448fbbc1291bf022181296f33d44550dfeff3e3d15f7a833847f` |
| D05 / R5 | `qiguang-c03-boundary-r01-d05-last-tip.png` | 1,112,306 | `06b2bc5d91f2084c168f6d316248aae156bc373f8195b0370164f30b27e96350` |
| B05 / 原件 | `qiguang-c03-book-r01-b05-release.png` | 1,113,636 | `6e9ffa449b80e6059d12d17d01396496e261668a476d3f4be6e091f6c9629a34` |
| P00 / 原件 | `qiguang-c03-keyposes-r01-p00-idle-e02.png` | 1,081,243 | `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63` |

### 2.2 实际选稿修订

U01 多次出现画布/书宽变化，最终第六稿保留固定画布并露出触底书尖；未选第七稿仍保留追溯。U05 初稿书偏宽、掌底过近，第三稿修正同书比例与双掌间隙并恢复短裤；U06 第四稿由 U05/3 派生，保留短裤和手势，实际上移幅度小于提示词目标。

D01 第三稿恢复裤腿浅蓝翻边。D05 前四稿未保持画布，最终第五稿以 **U01/6 作编辑目标、D04/1 作参考**，形成最后书尖；它不是对 D04 已验证的刚性平移。最终新图仍有前襟色边、书位间隔及外侧靴底差异，按实际图稿记录，不宣称人物像素复制。

## 3. 只读几何与实际目视

### 3.1 两类测量分开

旧全宽脚区 alpha 会包含前景书。本轮采用左靴外侧 ROI `[400,1250,475,1350)`、右侧 `[640,1250,720,1350)`，alpha≥128，记录 **exclusive 可见底边**。十六件的两处 ROI 均经实际原图确认可见、没有书体遮挡；不将该外侧统计扩大成完整脚锚点。五原件字节未变，新数值口径不能与历史全宽测量混算。

底行 y=1447 的书像素另记。仅以下三个书区可在下部独立区域 `[0,1350,1086,1448)` 识别并测量：

| 帧 | alpha≥128 半开包围盒 | 宽×高 | 实际意义 |
|---|---|---:|---|
| U01 | `[480,1423,604,1448)` | 124×25 | 书顶首次与下沿相接 |
| D04 | `[489,1364,633,1448)` | 144×84 | 书体已部分跨出下沿 |
| D05 | `[479,1419,616,1448)` | 137×29 | 仅剩最后书顶/页块 |

这些是实际选稿的可分离区域；其余书顶不报精确实测。brief 中目标 y 继续标为目标，不能抄入输出测量。

相对 P00，外侧底边最大差为 **左 +12、右 +13 源 px**，最大约 **2.23 / 4.45 两档文档 px**。U06→T01 左/右上回 5/6 源 px。D04→D05 从 1334/1334 回到 1326/1324，左/右上回 **8/10 源 px**；底行书区中心从 561 到 547.5，**左移 13.5 源 px**，约为小/大档 2.31/4.62 文档 px。没有对图像做位置归一化。

### 3.2 两档离线原画实看

十六件原图已实际查看。小档六页 96 格与大档六页 96 格均已逐格实际目视，**合计 192 格，没有进入本机前必须重画的新增静态阻断**。五背景为浅、深、灰、棋盘格、复杂底，另含参考线页；小档另直接复看六个重点单格。

U01/D05 的薄书顶在深底仍可读，U02 书体完整进入，U03/U04 及 D01–D03 的书在腿靴前，D04/D05 从画布下沿离开，人物呆毛、星饰、衣摆与双靴保持完整。深底发尖/靴筒对比偏低，轮廓仍连续。U05/U06 双掌与书分离，短裤识别点已恢复。

本机实播保留三项观察：**U05/U06 前襟灰蓝边块与金线变化；非等距书位，尤其 U05→U06 较小、U06→T01 较大；D04→D05 的末尖左移和外侧靴底上回。** 这些在单张两档静态不阻断，正常速度切镜尚未执行，不能记作无跳位或完整连续物理动画。

## 4. 工具实现与配置时序

已新增可选 `boundary` 组，保留 keyposes/book/contact 三组十条已验收脚本。当前 `previewVersion=pose-0.4`，`schemaVersion=1`、`kind` 和字段结构保持；phase 分别为 enter / boundary-in×6 / hold 与 enter / boundary-out×5 / exit，重复阶段通过 `phaseIndex` 区分。八/七段总时长是配置值，原画实测尚待本机。

| 脚本 | 配置顺序（ms） | 总计 | 自然/减少终态 | 实测 |
|---|---|---:|---|---|
| boundary-enter | B01 260 → U01 100 → U02 100 → U03 100 → U04 100 → U05 100 → U06 120 → T01 360 | 1240，8 段 | T01 | pending |
| boundary-exit | T06 240 → D01 100 → D02 100 → D03 100 → D04 100 → D05 120 → B05 360 | 1120，7 段 | B05 | pending |

Stop 回 P00，P00 同时是播放依赖。其余依赖按当前脚本而非全十六件判断；换组、导入、暂停/取消、隐藏、减少动态和退出清理沿用已验收规则，实际复验结果另填。

### 4.1 工作树工程证据

Linux / Node v24.22.3 实际运行 **16 项纯逻辑（原入口 6＋分镜 10），退出码 0**；**3 组真实页面源码 VM 通过**。VM 分别检查 17 种方向局部缺图/P00 依赖、共享 T01/T06 替换与暂停游标取消、八/七段完整停留及自然终态/Stop/减少动态。它使用替代解码器与最小节点，属于源码行为验证，不是 PNG 解码、浏览器渲染或原画实播。

`boundary-code-review/result.json` 为 **7,542 bytes**，SHA-256 `25c0baca2876e5860c2669325548e7a46bb86316a369eea442483fb41f2f87ca`，绑定六份工作树源码；逻辑日志 SHA-256 `ed98cbaccc1f10f0ac404d6d68e581a0d899a3be63ae3fcb6498a8086e0a49a1`。VM 首次执行仅因默认 Node 报告的计数解析失败，改用显式 TAP 后通过，原失败脚本和记录保留。

浏览器测试已定义 **23 组（原入口 10＋分镜 13）**，覆盖下沿源像素、完整画布、八/七段及跨组来源等新增情形；本环境缺少可用 Chromium 二进制，**本轮未执行**。以上工作树检查不计为最终干净 PR head 的四组门禁。

### 4.2 对旧组与主应用的独立保护复核

独立只读复核重算工程 result、逻辑日志及六份源码摘要，全部匹配。与启动 main 比较，旧六个姿势/脚本目录、三个审阅组值及七个共用核心函数完全一致；页面变化仅为两个 phase 名称与版本号，原渲染、调度、导入、清理和默认 keyposes 组不变，固定画布仍为 1086×1448。代码改动只位于独立 art-preview 的六个文件，A7、原生播放器、Core/公共契约及既有质量报告均无本轮修改。

复核记录 `boundary-doc-review/result.json` 为 **2,602 bytes**，SHA-256 `1d5138be69ca3ce3def7fa099e412b6e75ca332b2cc2f5c48b167fbcbefd2fb8`。这是源码与差异检查，旧三组的本机兼容实播仍按本地任务执行。


## 5. 对照表、校样与证据范围

无标签表 `qiguang-c03-boundary-r01-sheet-4x4.png` 为 **4×4、4344×5792 RGBA，17,206,577 bytes**；SHA-256 `d8b7b678d9c32e2ccc60e8da22b33a6f670d700fb15a5db758d0952024adf407`。16/16 格与对应源 RGBA 相等。顺序是 B01/U01/U02/U03；U04/U05/U06/T01；T06/D01/D02/D03；D04/D05/B05/P00。

192 个单格、12 张总览、两份各六页 PDF 已生成；逐件摘要/尺寸、16 件来源、32 个靴外侧 ROI 与 16 条底行诊断均被核验，192 单格与所属总览区域像素对应。1×/2×是离线文档舞台尺寸 186×248 / 372×496，不是网页 CSS 截图或物理显示器 DPR。4×4 表只作对照，不能按 4×2 表情表导入。

| 校样 PDF | 页数 | bytes | SHA-256 |
|---|---:|---:|---|
| `qiguang-c03-boundary-r01-proof-1x.pdf` | 6 | 26,389,603 | `38f7b5a392c8af3f328b711d5be2bd53ccd5e1de280aab03e2441a2438cb09bf` |
| `qiguang-c03-boundary-r01-proof-2x.pdf` | 6 | 26,407,738 | `c0abc41b83883c2a4beab8af0e80625ceb9ca03cfc4c2a13b6227b519d27510f` |

原始证据位于交付包，Git 摘要仅引用以下完整记录，不复制 192 格大结构：

| 记录 | bytes | SHA-256 |
|---|---:|---|
| `docs/asset-audit.json` | 50,763 | `0d9732594185fb613d654c7095d42411795dbeeb18ceeefd60fb38f581e6fed5` |
| `docs/final-inputs.json` | 8,725 | `7481baa1d96f20a25faef449ff6775904e74d56d3e5527b4ed2cedef834f93de` |
| `docs/sheet-manifest.json` | 7,359 | `584ebc18cd380c4509f474ba6f678a5efa970243d02653cc96b34d2d1a3e2eac` |
| `offline-proof/manifest.json` | 170,492 | `c765a30f80a4ffa09cd7a8faa30781ce1b2c7530757e3f9b0980e1760b6eee27` |
| `docs/proof-integrity.json` | 102,917 | `32f0dfc397fd573748afeff938179cd2b66d35b9f24fec99c6aae597fb5fc699` |
| `docs/offline-visual-review-1x.json` | 50,422 | `5487231e3cafc75646b1a67107acfcf03ae105f21e86447ff4ea7bdc6a1c8be5` |
| `docs/offline-visual-review-2x.json` | 43,050 | `a1e4785af169c1e2010ddb0705e1717a2ef0a14b07153e645fa3bf1b728362d8` |

技术 manifest 中历史 `visual_review=pending` 字段保留；实际人工结论由独立的 1×/2×审阅记录提供，不把技术生成成功当作人工通过。

| 项目 | 当前结果 |
|---|---|
| 原图、来源和透明画布 | 16 件通过；5 原件逐字节不变，11 选稿完整追溯 |
| 同尺度表 | 16/16 格像素对应通过 |
| 离线技术 / 实际目视 | 192 单格、12 总览、2 PDF 技术核验完成；两档各 96 格实际实看完成 |
| 工作树工具 | 16 逻辑＋3 源码 VM 通过；23 组 Chromium 定义尚未执行 |
| 本机网页原画 | 128 背景＋32 参考线＝160 对静态计划；实播/控制及真实时长 pending |
| 最终四组 | 最终干净 PR head 的 contracts/synthetic/art-preview/native-workshop pending |
| ZIP 归档 | 已封存；CRC 和清单内 304 件的 bytes/SHA-256 均通过，共 305 件含清单自身 |

交付 ZIP `qiguang-book-boundary-c03-r01-2026-11-26.zip` 为 **120,972,317 bytes**，SHA-256 **`1a80e2a2217dcaef37fc17ae9a9ec3ed7b63ee4a9fccd41a9de96af91a11f8d2`**。包内 `FILE-MANIFEST.json` 为 51,004 bytes，SHA-256 `34b3600b390bca175edbe3d88c475e31cafc736476a9ea563bba5857df891102`。独立外部 `qiguang-book-boundary-c03-r01-archive-verification.json` 保存验包结果；ZIP 不嵌入自身摘要。包内还提供便携预览、可复制 `LOCAL-CODEX.md`、原字节工程/源码保护证据及制作派生记录。

## 6. 下一交付与完成条件

下一步是本机接包，完成十六图 160 对静态、两条八/七段正常速度实播与同台返回、全部控制/导入/共享来源及退出清理。四份 PNG/UI/事件/时长证据须来自实际页面；原稿或真实切镜出现阻断时再按具体帧返修。

最终干净 head 四组全部为 0、clean_commit=true、受测 SHA 与最终 head 相同且适用专项通过后，按既有授权合并并关闭 #86。Actions 保持关闭，native-workshop 既有门禁照常执行，本轮不新增 30 分钟常驻。物理 2×、iPhone、原生正式资源接入、分层/建模与生产外部道具系统仍归后续专项。
