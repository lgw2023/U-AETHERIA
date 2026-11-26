# 栖光 C03 接书与离手接触中间图 R01 制作与复核

**日期：** 2026-11-26 · **Issue：** [#83](https://github.com/lgw2023/U-AETHERIA/issues/83) · **状态：** 六张新图及 120 格离线目视完成，可进入本机网页复核；本机原画/浏览器与最终四组门禁待验。\
**启动 main：** `62f10bbf39891ada57ecf125e12895fff70bf865` · **分支：** `art/qiguang-book-contact-20261126`。\
**入口：** [制作 brief](../art-direction/qiguang-book-contact-production-brief.md)、[本地 Codex 任务](../art-direction/prompts/qiguang-book-contact-local-codex-2026-11-26.md)、[实际生成提示词](../art-direction/prompts/qiguang-book-contact-generation-2026-11-26.md)、[机器记录](qiguang-book-contact-c03-r01-2026-11-26.json)。

## 1. 已完成基线与本轮范围

PR #82 已合并，Issue #81 已完成。最终受测 head `e443d6e6c8e59a934e6fcda41a110548df4f59de` 的四组本地检查通过、工作树干净；summary SHA-256 为 `2637c04a81e1f986657260bd9e59a5de3efec7d9b3ef4ea1ae6ea81682a3c3b7`。上一轮九图/三段的 90 组静态、147 组实播/控制共 237 对证据，以及 14 项纯逻辑、19 组 Chromium 的通过结论继续保留。[已验收书本报告](qiguang-book-transitions-c03-r01-2026-11-26.md)

B04 第五稿头部带宽 808 源 px（P00 为 799），靴区下边界 1330（P00 1323；相邻 B02/P04 1324），大档可见轻微下沉、脚底仍在安全区，已接受。本轮不改该原件、不重开返修。#61/#69/#73/#77/#81 保持 Completed，DeepSeek 与 A5/A6、并行 A7 的各自成果保留。

本轮补局部接近/接触/握稳和下降/松手/回撤。B01→T01 的书本来源、T06→B05 的最终离场路径仍未指定。T06 中书完整可见，双手已离开并回撤；六张关键图不等于完整连续道具进出动画。

## 2. 实际素材与修订链

十张均经完整解码核对为 **1086×1448、8-bit RGBA PNG**；四旧端点字节与已验收原件一致，六张新图保留生成原始字节和 alpha。以下文件均在交付包 `raw/`：

| ID | 文件名 | 选稿 | bytes | SHA-256 |
|---|---|---|---:|---|
| P00 | `qiguang-c03-keyposes-r01-p00-idle-e02.png` | 原件 | 1,081,243 | `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63` |
| B01 | `qiguang-c03-book-r01-b01-reach.png` | 原件 | 1,078,915 | `f0c5ed727deae8aee7beeb5db57086001dcdcbb4e73047ea31af35c58f3ef8b8` |
| T01 | `qiguang-c03-contact-r01-t01-approach-gap.png` | 第 4 稿 | 1,121,455 | `834830ef2527398406dff206f611305735c02b772cd7fc0ff14791083a5a083c` |
| T02 | `qiguang-c03-contact-r01-t02-first-touch.png` | 第 3 稿 | 1,102,872 | `a382dfa877206581b823c753b37fa8cf3d5fbb1546d3f71c13dcc113581d51dd` |
| T03 | `qiguang-c03-contact-r01-t03-grip-occlusion.png` | 第 1 稿 | 1,070,054 | `07054b8b7f0c8676104f2360a622eb9388c6f258c068d3558522ecb002b99361` |
| B02 | `qiguang-c03-book-r01-b02-catch-low.png` | 原件 | 1,057,102 | `737ed5e7fb0f6f14aedd00d1d31541d2a6c43a50041657badbfd421aced69c10` |
| T04 | `qiguang-c03-contact-r01-t04-lower-held.png` | 第 1 稿 | 1,070,905 | `534326da55cf42a1e66c53309c8de02758f1d5c6de541962cb1c6d7308240358` |
| T05 | `qiguang-c03-contact-r01-t05-support-release.png` | 第 3 稿 | 1,091,265 | `ab5cccc24e512baeaba73598318583b75f17821add8912d230a6fcd6bdcd9088` |
| T06 | `qiguang-c03-contact-r01-t06-fingertip-clear.png` | 第 1 稿 | 1,117,472 | `eaf51ca049cb0768d104419a59cb062211d0ce2ee70107636ed42f7140840e22` |
| B05 | `qiguang-c03-book-r01-b05-release.png` | 原件 | 1,113,636 | `6e9ffa449b80e6059d12d17d01396496e261668a476d3f4be6e091f6c9629a34` |

本轮实际 **13 次 imagegen 调用**。T01 前三稿出现衣摆/短裤偏长或整体下移，未选入；第 4 稿重新使用 B01 与 B02 制作。T02 前两稿先修接触再收敛书宽，选第 3 稿。T05 逐次修正新露出的深色裙状区域、过短裤脚，选第 3 稿；T03/T04/T06 均选第 1 稿。完整提示词、输入/输出摘要、弃选与修订理由见[生成记录](../art-direction/prompts/qiguang-book-contact-generation-2026-11-26.md)和包内 `docs/provenance.json`。

包内 `generation-inputs/` 仅保留 T02/2、T05/1、T05/2 三张来源中间稿；它们不是最终验收帧。弃选 T01 链和 T02/1 通过原始记录的输入/输出摘要追溯。最终十图只从 `raw/` 导入，不以程序裁紧、镜像、重采样、补绘或拼贴修改原画。

## 3. 技术打包与离线产物

四步审计、拼表、PDF/PNG 生成及独立核验均实际退出 0。十格无标签表为 **5×2、5430×2896 RGBA**，格序 P00/B01/T01/T02/T03、B02/T04/T05/T06/B05，**10/10 格 RGBA 与原图一致**。文件 `qiguang-c03-contact-r01-sheet-5x2.png` 为 **10,530,624 bytes**，SHA-256 `d68c7a95f4396dbfdb26b9b7bac84f78d742237e9ce2639de0f947dd1bdaebbf`。该表是对照产物，不是原工具 4×2 表情导入格式。

ReportLab 4.4.9 嵌入原始 PNG，MuPDF 1.26.6 以 96 dpi 渲染，Python 3.12.14/Pillow 13.0.0 只读核验。两档文档舞台 186×248 / 372×496，五背景及参考线各一页，共 **120 单格、12 总览、两份各 6 页 PDF**。120 单格与其对应总览区域逐像素一致，源文件摘要在生成前后不变。全部源图、场景、总览与 PDF 的 bytes/hash/尺寸校验通过，逐件绑定归 `offline-proof/manifest.json` 与 `docs/proof-integrity.json`。

| PDF | 页数 | bytes | SHA-256 |
|---|---:|---:|---|
| `qiguang-c03-contact-r01-proof-1x.pdf` | 6 | 16,035,073 | `3ba25dff0270e75a6da0bb9051f38ba2225dcac588d31786acf49ecb433d298e` |
| `qiguang-c03-contact-r01-proof-2x.pdf` | 6 | 16,046,412 | `a128fa41df156f525dfd363b649fc16cc5be8ff57541898cfb7d248c49d34bc3` |

技术核验与实际目视分别登记。生成时 manifest 中的 `visual_review=pending` 保持原样，实际审阅结论由独立的大小档记录绑定同一 manifest，不修改已核验文件来假定完成。

## 4. 实际离线目视

独立美术审阅打开了 **10 张原图和 6 张小档总览的全部 60 格**；主审打开了 **6 张大档总览的全部 60 格**。两档 120 格均实际看过，未发现进入本机前必须重画的静态阻断项。小档原尺寸图辅助核对细指接触，大档可直接观察点触、环握和金边遮挡。此结论是离线文档审阅，不是同舞台播放、真实浏览器或物理屏幕验收。

| 新图 | 实际观察 | 留给本机的重点 |
|---|---|---|
| T01 / 第 4 稿 | 完整闭书在双掌之间，左侧间隙清楚、右侧较窄；衣装较弃稿回近 B01 | 书体偏画面左侧；T01→T02 的横向移动须在同一舞台观察，不写固定书脊或零平移 |
| T02 / 第 3 稿 | 左侧食指到达金色书脊边，右侧指尖接书底，双掌尚未包握 | 小档伸指轮廓与 T03 可区分，细接触结合原尺寸；不宣称与 B02 像素等宽 |
| T03 / 第 1 稿 | 多指跨过金脊/金边并遮住局部封面边缘，右掌托底 | 与 B02 的差异较细，检查点触→包握→持稳的可读顺序 |
| T04 / 第 1 稿 | 双手随闭书下降，握脊和托底仍接触 | 检查下降量和手书连续性；未单独测量书体包围盒 |
| T05 / 第 3 稿 | 右托手张开离开书底，左指仍接触；白金前衣片和蓝短裤恢复 | 书位继续降低；靴底较基准低，衣装局部线条并非原件复制 |
| T06 / 第 1 稿 | 完整书体仍在下方，两手与书明显分开，已开始回撤 | 应写“已离手后回撤”；间隙扩大和手回撤速度待实播，最终离场仍未画 |

浅/灰底可读出皮肤、外衣与深蓝金边书封；深底发尖和靴筒对比偏低但轮廓连续，未见明显整圈浅边。棋盘底显示透明留空，未见矩形残底；合成复杂背景下脸、手和金边书仍可定位。呆毛、星饰、衣摆和双靴均完整。E02 视觉身份沿用，但头宽、衣褶和配色细节不是逐像素复制。

### 4.1 只读几何记录

测量使用 alpha≥128，头部带源 y=[70,730)，靴区 y=[1190,1340)，下边界为 exclusive。P00 头部带宽 799、靴底 1323；B01/B02/B05 靴底 1325/1324/1325。六张新图如下：

| 新图 | 头部带宽（源 px） | 靴底 y | 相对 P00（源 px） | 折合小 / 大档文档 px |
|---|---:|---:|---:|---:|
| T01 | 804 | 1327 | +4 | 0.69 / 1.37 |
| T02 | 806 | 1329 | +6 | 1.03 / 2.06 |
| T03 | 799 | 1324 | +1 | 0.17 / 0.34 |
| T04 | 799 | 1325 | +2 | 0.34 / 0.69 |
| T05 | 803 | 1331 | +8 | 1.37 / 2.74 |
| T06 | 802 | 1331 | +8 | 1.37 / 2.74 |

最大差值 **+8 源 px≈1.37/2.74 文档 px**。源图未做脚底归一化；离线并排可见这些差别，但不据此判断真实时序无跳动。本机需重点看 T01→T02 横移、T02→T03 握包、T05→T06 间隙扩大及新图与四旧端点的头脚变化。上一轮 B04 下沉的接受结论不会自动替代本轮判断。

### 4.2 仓库外证据索引

以下路径均相对于交付包；完整 120 场景结构仅存在其 manifest，不在仓库 JSON 重复复制。

| 记录 | bytes | SHA-256 |
|---|---:|---|
| `docs/asset-audit.json` | 12,096 | `e24e00527b3d563bf52a3a6dad98b6e92595715e29c71b6b9366f7b3bfc47ef8` |
| `docs/provenance.json` | 15,618 | `f7644e0427fcbf18602e8bf82e8a87e1ec5761f650c90c444b6afdf5ebe01d0b` |
| `docs/sheet-manifest.json` | 4,799 | `fd786ca4952f1e05ba139c985758708e97c655dc1972e3dc39062cb01c86f4bc` |
| `offline-proof/manifest.json` | 108,293 | `96e1c6a3fc8fc405e311bb143973c1df86734a5749bd7a1984b79a1ef581b754` |
| `docs/generation-summary.json` | 2,937 | `933e15ee435ee3e240972e3999490de10ae57b922a497f955a0def1d447eafa7` |
| `docs/proof-integrity.json` | 65,248 | `3bdef2473d7dc6c763f00be4ac94ae02b6cd9acc1009a29d5d0033bad4f384c4` |
| `docs/offline-small-review.json` | 68,964 | `58eb72cd2c60605aa57be7b2df9d7eb906dee893788f3890995fdfb9a39ec6af` |
| `docs/offline-large-review.json` | 52,919 | `88c473e14ee84894315b7c91f814c97293c72b93b532b51b91d6792d754e1b16` |

## 5. 工具实现与已执行工程检查

独立 `pose-preview.html` 已增加 `contact` 组，保留默认六图/五段 `keyposes` 和九图/三段 `book`。新组十张输入、两条五段分镜；Stop 回 P00，缺 P00 禁用。各脚本按实际依赖启播，P00 同时作为播放与 Stop 的必需图；导入已知 P/B/T 不自动换组。版本 `pose-0.3`，schemaVersion=1、kind 与原有 JSON 字段保持不变，复用现有组、来源、依赖和阶段索引。

| 片段 | 配置顺序（ms） | 配置总计 | 终态 / 减少动态 | 两档实测 |
|---|---|---:|---|---|
| contact-receive | B01 260 → T01 300 → T02 360 → T03 360 → B02 500 | 1780 | B02 / B02 | 待本机 |
| contact-release | B02 300 → T04 360 → T05 360 → T06 360 → B05 420 | 1800 | B05 / B05 | 待本机 |

Linux / Node v24.22.3 工作树检查实际通过 **15 项纯逻辑和 2 组实际源码函数 VM 复验**。与启动 main 比较，POSES/BOOK_POSES/SCRIPTS/BOOK_SCRIPTS 四份旧目录序列化值不变，原八段脚本保留。VM 验证部分/跨组导入与共享 B02 替换、缺 P00 禁播/禁 Stop、暂停游标失效，以及第五阶段完整保持、RAF 前导出完成、B02/B05 自然终态与 P00 Stop 的差别。

`evidence/code-review/result.json` 为 2,472 bytes，SHA-256 `a5ab5b1c523eb10fb741b2c1279b14ecf5eb5f2711f3dd6f216d1f7d18f458a9`，绑定六份源码摘要。检查时 HEAD 为启动 main、工作树含本轮改动；受控 decoder/最小节点不等于真实 PNG 解码、浏览器渲染或原画实播，也不是最终干净 head 四组门禁。**21 组 Chromium 定义（原入口 10＋分镜入口 11）尚待本机运行。**

## 6. 本机验收与收尾状态

| 待执行项 | 计划与完成要求 | 当前状态 |
|---|---|---|
| 原画静态网页 | 80 组四背景＋20 组参考线，共 100 对 PNG/UI JSON，两档逐件目视 | pending |
| 原画正常速度实播 | 两档各播放两条五段分镜，记录各阶段真实事件、截图/导出与实际时长 | pending |
| 同台切换与控制 | 前后点选、端点返回、暂停/Stop/换组/隐藏/减少动态、部分及跨组导入、清理 | pending |
| Chromium 合成 | 当前定义 21 组，实际通过须绑定源码/运行记录 | pending |
| 最终四组本地检查 | 干净最终 PR head、四组退出 0、clean_commit=true、受测 SHA 相同 | pending |
| ZIP 封包 | CRC、逐件清单、bytes/SHA-256、清单自身计数 | 已封存，203 件逐项与 CRC 通过，见下文 |

交付包 `qiguang-book-contact-c03-r01-2026-11-26.zip` 为 **75,705,269 bytes**，SHA-256 `67f52cc9838e550e1969220006350ff72f66d12ad6d14ebb7270f2b9ef41ee9e`。204 文件含清单自身，其余 203 件 bytes/SHA-256 与 ZIP CRC 全部通过。`FILE-MANIFEST.json` 为 34,328 bytes，SHA-256 `72e8d53610ecc880eac2ed90024ed7d91032cfab41fa143aaecdc6f067b5d4eb`。包外核验记录为 `qiguang-book-contact-c03-r01-archive-verification.json`。封包后不修改包内记录；最终发布提交及本机证据在 PR 和本报告另行绑定。

真实网页两档为 186×248 / 372×496 CSS 舞台，截图按实际整数外包围原样保存。原件、PDF/PNG、ZIP 和完整日志留在仓库外，公开记录保存脱敏索引及摘要。最终回写受测 SHA、平台/工具版本、配置与实际时长、事件范围/丢弃数、返回端点和退出结果；四组和适用专项通过后按既有授权合并并关闭 #83，Actions 保持关闭。

本轮不改原生常驻逻辑，不新增完整 30 分钟常驻，既有 native-workshop 门禁仍执行。下一交付为本机网页结果与必要修订；书本来源和完整离场、更多连续中间图、分层建模及正式接入继续独立推进。
