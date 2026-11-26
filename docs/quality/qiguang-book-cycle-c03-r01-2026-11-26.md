# 栖光 C03 完整取放书节奏 R01 制作与审阅记录

**日期：** 2026-11-26 · **Issue：** [#89](https://github.com/lgw2023/U-AETHERIA/issues/89) · **状态：** 原件汇总、三段配置、18 项逻辑及两档 96 面板静态接缝审阅完成；离线视频已生成并核验，正常速度网页和最终本机验收待执行，以 Draft PR 交付。\
**启动 main：** `a31fe81e9985207063e20dbb037a880389304eb0` · **分支：** `art/qiguang-book-cycle-20261126`。\
**入口：** [brief](../art-direction/qiguang-book-cycle-production-brief.md)、[本地 Codex 简版/完整任务](../art-direction/prompts/qiguang-book-cycle-local-codex-2026-11-26.md)、[机器记录](qiguang-book-cycle-c03-r01-2026-11-26.json)。

## 1. 基线与本轮范围

最新主线包含 [A8](avatar-a8-stream-continuity-acceptance.md) 和 #88。#88 最终受测 `d2ba30d45e698409d74919b33b73478ff3aa4093`，合并为 `7d35d3efdfe4a700339bd3ae108087e48cf44481`；两者文件树相同。下沿阶段共 430 对原画 PNG/UI JSON、70/70 基准恢复、60 次改选/Stop、16 逻辑/23 Chromium 及最终四组全部通过，既有原生短驻留 125.02 秒。[下沿报告](qiguang-book-boundary-c03-r01-2026-11-26.md)

其最终 summary SHA-256 为 `515b02ead71ce7af41259721bab469e18adbf460a146f00cd6090e3deacca6d0`，原画索引 SHA-256 为 `887208f76b6244152f25e02020f477d74c83556c4cf22c781de6a57477f71139`。原导入页 dropped=27 已由真实分批导出拼合为 1–277 连续事件；不改写成从未截断。旧 U/D 色边、书位与脚底差异及 B04 第五稿继续按原接受结论保留。

本轮复用已验收原图，把下沿入场、接触、开合书、阅读、离手、下沿离场和 B05→P00 放到一条时钟中。整段连接的首次审阅与旧单图验收分开；是否补帧由实际节奏和接缝观察决定。

## 2. 原图与首次接缝审阅

输入为 P00/P03/P04、B01–B06、T01–T06、U01–U06、D01–D05，共 **26 件**完整 1086×1448 RGBA 原件。P03 仅作静态视线对照，播放实际使用另外 25 个 ID。本轮没有生成或程序修补新原画。

独立原图复核已实际打开全部 26 图：完整解码与已验收摘要 26/26 匹配，9 个共享端点副本匹配。静态结论为可组成首轮完整链，没有必须先重画的新增条件；正常速度节奏尚待实际观看与本机播放。

原始审阅记录 `cycle-motion-review/review.json` 为 37,827 bytes，SHA-256 `1092008171359d4ae8b90ba43683d56b260ba1b059ad71945e0f440a1e1841a3`；Markdown 记录为 10,798 bytes，SHA-256 `c97e53d31e71b83444f52c1d7476588063333753f89b564314c375c29d653f0c`。交付副本使用 `docs/original-seam-review.{json,md}`，原字节保留。

汇总来源清单 `docs/asset-intake.json` 为 **20,767 bytes**，SHA-256 `870d95ef8cccbe45a30e779a27cd7123a8a1d544378598437b7d35f037137bd1`，核对三份已验收包中所用的 **35 个来源条目、26 个不同原件和 9 个共享副本**。它只核本轮所用条目，不冒充重新完成三份旧 ZIP 的全量验收；逐图目录以该清单为准。

十二个重点接缝 J01–J12 定义于 brief；本轮优先判断 T03→B02 承重、B02→B04 抬书、B03→P04 展开、P04↔B06 阅读回视、B02→T04 下降、T06→D01 接续和 B05→P00 收尾。旧接受差异不是预设返修项。

## 3. 工具与配置

可选 `cycle` 组显示 26 图目录，P03 可缺省。共用调度、渲染、导入与清理继续使用现有实现；原 keyposes/book/contact/boundary 四组十二条脚本保持。新版本为 `pose-0.5`，JSON schema 1 与字段结构不变，新增阶段标签为 read、idle-return。

| 脚本 | 段数 / 配置时长 | 依赖图数 | 自然完成 / 减少动态 | 实播结果 |
|---|---:|---:|---|---|
| cycle-pickup | 15 / 3480 ms | 15 | P04 / P04 | pending |
| cycle-putdown | 14 / 3180 ms | 14 | P00 / P00 | pending |
| cycle-full | 30 / 8360 ms | 25 | P00 / P00 | pending |

Stop 回 P00，播放也需要 P00。完整轮中 B06 阅读保持 1600 ms、P04 回视 400 ms；合并处持时明确，不叠加局部脚本重复首尾。实际 Core 导出 `timing-r01.json` 为 **36,861 bytes**，SHA-256 `58d1dd32b4750d4090734f1e0b558a2e68b712671638bafbb023718bf9f096fc`；每段含 phaseIndex、起止毫秒和 50 fps 的半开帧区间，十二接缝均绑定实际阶段与时刻。该配置不含运行实测。

Linux / Node v24.22.3 实际 **18/18 项逻辑通过，退出码 0**；语法、差异检查与公开素材门禁也通过。工作树源码核对确认旧四组十二条脚本、既有姿势目录和导出函数原值保持；五个 preview 文件有改动，HTML 未改，页面逻辑只新增两阶段标签与版本号。便携版九个运行文件及 LICENSE 的来源摘要归 `docs/tool-source-index.json`（3,163 bytes，SHA-256 `e04549a539e58c1312debb6feb0be8f4ada5734e733ee3781e3504f15a4f90d3`）。

工程结果 `evidence/code/result.json` 为 **7,413 bytes**，SHA-256 `8cd0d372d2a91fc163ff207caf00038901124eaff085b420c07d00f27031c2d0`；原字节日志与脚本由 `docs/code-evidence-index.json` 绑定（1,071 bytes，SHA-256 `7486a257e37a55a9a67e54a3262044cd5ad06053144ef86d088ff65474a9ee94`）。这是工作树检查，最终干净提交的门禁另记。本轮未新增源码 VM，不把旧阶段 VM 计为本轮执行。

本轮已有 **25 组 Chromium 定义（原入口 10＋分镜 15）**，新增两项验证整段与可选静态图。当前环境只有不可运行的 launcher，缺少浏览器实体，启动退出 127；未启动 Chromium 测试套件，合成与原画网页均留本机执行。

## 4. 离线交付与证据范围

十二接缝按两档、浅/深底形成 **48 对 / 96 面板**，归入 8 张总览和两份各 4 页的 PDF。两档均已逐页实际查看，各 24 对 / 48 面板；接缝动作可辨，没有新增必须先重画的条件。J12 中 B05 外摊指尖收近身体回到 P00 的关系清楚，收尾是否自然仍由正常速度实播判断。B04、T/U/D 组既有接受差异保持。

技术核对通过：144 个裁切区域与对应总览像素相同；PDF 中 32 张完整 RGBA 嵌图与所用的 16 个不同原件逐像素相同；8 页重渲染及独立 Poppler 96 dpi 核对完成，26 原件前后不变。这些技术页核对不增加艺术审阅的 96 面板计数。生成清单保留生成时状态，实际目视结论由随后追加的独立记录绑定。

两份 MP4 均按实际完整轮配置导出 **50 fps / 418 帧 / 8.36 秒**，全帧时间戳从 0 到 8.34 秒。小档成片 444×400，内含两块 186×248 舞台；大档 816×648，内含两块 372×496 舞台。实际查看了小档 B06、大档 B05 校样和成片 8.06 秒解码的 P00 静帧，返回画面无书残留。编码与静帧核对已完成，未进行正常速度人工视频审阅；MP4 为有损离线硬切预览，不计作原画像素恒等、网页调度或控制证据。

| 交付文件 | 字节数 | SHA-256 |
|---|---:|---|
| `offline-proof/qiguang-c03-cycle-r01-seams-1x.pdf` | 25,779,344 | `dd1f0530260e642fdeaddb2146ecfb32ae9573b0b4f028338da183492fa6228b` |
| `offline-proof/qiguang-c03-cycle-r01-seams-2x.pdf` | 25,779,338 | `9a8c9bc6263725498cd99e2f2f339805844cc8eae8aa87b3e936f5b4b90db57a` |
| `offline-video/qiguang-c03-cycle-r01-offline-1x.mp4` | 280,929 | `30f36aa4d2af9fe6a0a3d656ccdf7dc5b4ee1be169cbe09dd1a1be4895c9c77d` |
| `offline-video/qiguang-c03-cycle-r01-offline-2x.mp4` | 771,165 | `eb24cec1f03c0eb0b1ed8d0ee488115fcb010bb1f65f9599942265234ac15bec` |

逐项证据位于交付包的 `docs/seam-index.json`、`offline-proof/manifest.json`、`docs/seam-proof-integrity.json`、`docs/seam-visual-review-{1,2}x.{json,md}`、`offline-video/manifest.json` 和 `docs/offline-video-build-review.json`；各文件 bytes/SHA-256 与两档观察范围绑定在本阶段 JSON，避免多处复制完整清单。

| 项目 | 当前状态 |
|---|---|
| 原图审阅 | 26 图实际打开、摘要/解码匹配，9 共享副本匹配 |
| 汇总来源清单 | 35 来源条目、26 原件、9 共享副本核对完成 |
| 接缝校样 / PDF | 2 PDF、8 总览、48 对 / 96 面板；技术核对和两档静态实看完成 |
| 离线 MP4 / 实际观看 | 2 份 418 帧成片与时刻核对完成；3 张静帧实际查看，正常速度观看待本机 |
| 工程逻辑 / 源码保护 | 18/18 逻辑通过，旧四组/目录/共用函数保持；本轮无新增 VM |
| Chromium / 原画网页 | pending，本机执行 |
| 最终干净 head 四组 | pending |
| ZIP 归档 | 121,350,524 bytes；299 件含清单，298 件摘要和 CRC 通过，封包前后源文件未变 |

交付包 `qiguang-book-cycle-c03-r01-2026-11-26.zip` 的 SHA-256 为 `f50c0ba72be34fc5f9efb34892332a2382969f17c9495b360a4a797598856c18`；`FILE-MANIFEST.json` 为 52844 bytes，SHA-256 `83622be7afe2b43b7ca46370f58acfac94066a31aa406104bbebac14255a8f57`。完整 298 件条目逐件核对，ZIP 中清单原字节与目录清单一致；独立 `qiguang-book-cycle-c03-r01-archive-verification.json` 记录封存结果。包内 brief/本地任务是封存时源码副本，最终提交与本机实测按后续 PR 记录追加。

## 5. 本机接续与退出条件

本机两档三段各正常实播一次，按实际数保存完整时长、事件、接缝与终态；十二接缝同台往返，返回 P00/P04 与同页同档基准逐像素比对。输入复核与首次整段观察为重点，不重计旧全量静态证据。

控制覆盖三脚本起段、代表性接缝、末段保持，完整轮加阅读/回视；记录实际 phaseIndex 和次数。复核暂停/恢复、换组、受控隐藏、两种减少动态、15/14/25 依赖与 P03 可选、共享端点替换、失败/快速/跨组导入及重载清理。事件截断如实保留 dropped 与真实分批导出。

最终干净 PR head 的四组均为 0、clean_commit=true、受测 SHA 与最终 head 相同且适用专项通过后，按既有授权合并并关闭 #89。Actions 保持关闭，既有 native-workshop 门禁照常，本轮不新增 30 分钟常驻。下一美术交付按实际发现的接缝形成补帧/持时任务；物理 2×、iPhone 和栖光原生接入继续另行验收。
