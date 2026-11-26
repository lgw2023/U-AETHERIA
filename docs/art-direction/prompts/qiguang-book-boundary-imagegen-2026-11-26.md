# 栖光 C03 书本下沿出入 R01：实际 ImageGen 制作追溯

**日期：** 2026-11-26 · **Issue：** [#86](https://github.com/lgw2023/U-AETHERIA/issues/86) · **制作基线：** `4dd28ec601bede9627ae1b2d44e555b3e9c95696`。

本轮实际调用 `image_gen.imagegen` **30 次**：入场 U 链 19 次、离场 D 链 11 次。最终选用 U01/6、U02/3、U03/1、U04/1、U05/3、U06/4、D01/3、D02/1、D03/1、D04/1、D05/5，共 11 张新图；与 5 张已验收原件组成 16 图审阅输入。两条制作链分别保留日志内顺序，不拼成未经记录的全局调用时间线。

所有生成输出在本次追溯中均完整解码并核对原始字节、尺寸与 SHA-256；11 张选稿与交付包 `raw/` 对应文件逐字节一致。19 张未选输出中，11 张实际为 1055×1491，其余 8 张为 1086×1448。没有通过重采样、裁切、重居中或 alpha 修补把弃稿改成合格画布。提示词中的“保持全部像素”“精确移动”等表述是制作要求，不能据此宣称输出与编辑目标逐像素相同。

制作范围见[制作 brief](../qiguang-book-boundary-production-brief.md)，实际美术与本机验收状态见[阶段报告](../../quality/qiguang-book-boundary-c03-r01-2026-11-26.md)，后续执行见[本地 Codex 任务](qiguang-book-boundary-local-codex-2026-11-26.md)。本页记录原图制作与来源，不替代网页实播、原生验收或完整连续动画验收。

## 1. 输入来源与交付索引

项目已验收的 C03、书本过渡与接触帧是本轮来源；没有重新设计角色。下列路径均相对于仓库外交付包。完整 30 次调用、43 个输入引用的字节数、尺寸、SHA-256、实际输出文件名与包内位置，见包内 `docs/generation-provenance.json`。未打包弃稿只保留原输出文件名与摘要，不写入本机绝对路径。

| 原件 | 交付包路径 | 本轮用途 | SHA-256 |
|---|---|---|---|
| B01 | `raw/qiguang-c03-book-r01-b01-reach.png` | 入场角色与空手基准 | `f0c5ed727deae8aee7beeb5db57086001dcdcbb4e73047ea31af35c58f3ef8b8` |
| T01 | `raw/qiguang-c03-contact-r01-t01-approach-gap.png` | 书形与接触前留隙参考 | `834830ef2527398406dff206f611305735c02b772cd7fc0ff14791083a5a083c` |
| T06 | `raw/qiguang-c03-contact-r01-t06-fingertip-clear.png` | 离场初段编辑来源 | `eaf51ca049cb0768d104419a59cb062211d0ce2ee70107636ed42f7140840e22` |
| B05 | `raw/qiguang-c03-book-r01-b05-release.png` | 部分未选尝试的衣装参考；离场终态 | `6e9ffa449b80e6059d12d17d01396496e261668a476d3f4be6e091f6c9629a34` |
| P00 | `raw/qiguang-c03-keyposes-r01-p00-idle-e02.png` | 舞台待机与停止基准；未作为本轮 ImageGen 输入 | `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63` |

最终派生链额外需要且仅需要下列两张未选原稿；均以原字节放入 `generation-inputs/`，不混入 `raw/`。U06/1 虽曾用于未选的 U06/2，但不在最终选稿派生链上。

| 未选中间稿 | 直接派生用途 | 保留路径 | 字节数 / SHA-256 |
|---|---|---|---|
| U01/3 | U01/6 的编辑目标 | `generation-inputs/qiguang-c03-boundary-r01-u01-attempt-03.png` | 1078590 / `21b687b2826c02debdd1ba3cb52d896f6822327879ee09b35a0a1fbe57c40831` |
| U05/1 | U05/3 的编辑目标；再由 U05/3 派生 U06/4 | `generation-inputs/qiguang-c03-boundary-r01-u05-attempt-01.png` | 1100276 / `80e05a9d97a42fe25475f6ffb07027228df31c324e3566294152af14ee53caed` |

追溯 JSON SHA-256：`1dd6aed04d8b390d099759ea024eb5e5d05e2c6d5bbaff050df3be12aed520a0`。它分别保存调用文本与包内提示词文件摘要：U 链 19 份文件仅比调用文本多一个末尾换行；D 链 11 份文件与调用文本逐字节一致。

## 2. 调用与选弃记录

“选用”表示已按当前最终输入清单选入本轮原图校样。D 日志里的 `selected_candidate_pending_offline_review` 与 D05 的 `candidate_pending_root_review` 保留为生成当时的历史状态；最终选择另由当前清单与输出摘要确认。D05/5 后经制作负责人实看允许入校样，不能把冻结日志的 pending 误读为当前选稿状态。

### 入场 U 链：19 次

| 链内序号 | 调用 | 实际输入顺序 | 输出尺寸 | 选弃与原因 | 输出 SHA-256 前 12 位 |
|---:|---|---|---|---|---|
| 1 | U01/1 | B01 → T01 | 1055×1491 | 输出画布为 1055×1491，未保持 1086×1448；弃选，未用缩放修补。 | `19e444e64f04` |
| 2 | U03/1 | B01 → T01 | 1086×1448 | 选用；见当前最终输入清单。 | `03bbaae1869a` |
| 3 | U01/2 | U03/1 → B01 | 1055×1491 | 输出画布为 1055×1491，未保持 1086×1448；弃选，未用缩放修补。 | `beecfc43b115` |
| 4 | U02/1 | B01 → T01 | 1055×1491 | 输出画布为 1055×1491，未保持 1086×1448；弃选，未用缩放修补。 | `7260e5e978b0` |
| 5 | U01/3 | B01 → T01 | 1086×1448 | 画布正确，但书顶宽约 182 源像素，弃选；它是最终 U01/6 的直接编辑输入。 | `21b687b2826c` |
| 6 | U02/2 | B01 → T01 | 1055×1491 | 输出画布为 1055×1491，未保持 1086×1448；弃选，未用缩放修补。 | `ce95409eb421` |
| 7 | U01/4 | U01/3 | 1055×1491 | 输出画布为 1055×1491，未保持 1086×1448；弃选，未用缩放修补。 | `4cb482c736c0` |
| 8 | U02/3 | U03/1 | 1086×1448 | 选用；见当前最终输入清单。 | `29245a7bd7fd` |
| 9 | U04/1 | U03/1 | 1086×1448 | 选用；见当前最终输入清单。 | `96f6c32f2be7` |
| 10 | U05/1 | U03/1 | 1086×1448 | 书偏宽、掌底靠书太近；未选为最终帧，但保留为最终 U05/3 的编辑输入。 | `80e05a9d97a4` |
| 11 | U01/5 | U02/3 | 1055×1491 | 输出画布为 1055×1491，未保持 1086×1448；弃选，未用缩放修补。 | `38c5f22a6690` |
| 12 | U06/1 | T01 | 1086×1448 | 缺少浅蓝短裤翻边；弃选。 | `4811797fd0b3` |
| 13 | U01/6 | U01/3 | 1086×1448 | 选用；见当前最终输入清单。 | `4663bb0f5e63` |
| 14 | U01/7 | B01 → U03/1 | 1086×1448 | 画布尺寸正确，但书更宽，未选。 | `2810c4e3e396` |
| 15 | U05/2 | T01 → B05 | 1086×1448 | 腿被拉长，书的位置不符；弃选。 | `a0b2bffb2896` |
| 16 | U06/2 | U06/1 → B05 | 1086×1448 | 翻边误画到外襟，形成宽裙状；弃选。 | `63289031c46e` |
| 17 | U05/3 | U05/1 → T01 | 1086×1448 | 选用；见当前最终输入清单。 | `cd069864ca88` |
| 18 | U06/3 | U05/1 → T01 | 1086×1448 | 书变宽且位置过近 T01，未选。 | `a45f762de67d` |
| 19 | U06/4 | U05/3 | 1086×1448 | 选用；见当前最终输入清单。 | `555683277a43` |

### 离场 D 链：11 次

| 链内序号 | 调用 | 实际输入顺序 | 输出尺寸 | 选弃与原因 | 输出 SHA-256 前 12 位 |
|---:|---|---|---|---|---|
| 1 | D01/1 | T06 | 1055×1491 | 输出 1055×1491，角色与书被放大；弃选，未用缩放修补。 | `fe9a485b916f` |
| 2 | D01/2 | T06 | 1086×1448 | 缺少已验收衣装中的浅蓝短裤翻边；弃选，改由 D02 重新派生。 | `afbfe8185ccb` |
| 3 | D02/1 | T06 | 1086×1448 | 选用；见当前最终输入清单。 | `facb7773ee30` |
| 4 | D03/1 | D02/1 | 1086×1448 | 选用；见当前最终输入清单。 | `1e8873b0013b` |
| 5 | D04/1 | D03/1 | 1086×1448 | 选用；见当前最终输入清单。 | `de24d0d83656` |
| 6 | D05/1 | D04/1 | 1055×1491 | 输出 1055×1491，角色缩放与站位改变；弃选。 | `637caf59b653` |
| 7 | D01/3 | D02/1 | 1086×1448 | 选用；见当前最终输入清单。 | `16673d043e15` |
| 8 | D05/2 | D04/1 | 1055×1491 | 输出 1055×1491，角色缩放改变；弃选。 | `63c8f5bd6917` |
| 9 | D05/3 | D04/1 → U01/6 | 1055×1491 | 两图参考后仍输出 1055×1491，角色缩放改变；弃选。 | `b9a9ccb7a244` |
| 10 | D05/4 | D04/1 | 1055×1491 | 输出 1055×1491，书顶变成淡化残片；几何和 alpha 表现不符，弃选。 | `b2508ad5f75e` |
| 11 | D05/5 | U01/6 → D04/1 | 1086×1448 | 选用；见当前最终输入清单。 | `06b2bc5d91f2` |

## 3. D05 的实际派生与连续性观察

D05/1–4 都未保持规定画布。最终 D05/5 改用 **U01/6 作为编辑目标、D04/1 作为参考**，重新制作张开回撤的双手与离场末尖；它不是对 D04 执行已验证的刚性下移。

按 `docs/asset-audit.json` 的 α≥128、半开区间测量：最底行 y=1447 的书顶横向区间从 D04 的 `[489,633)` 变为 D05 的 `[479,616)`，区间中点从 561 到 547.5，**左移 13.5 源像素**。固定外侧靴 ROI 的可见底部从左／右 1334／1334 回到 1326／1324，分别**上回 8／10 源像素**；这两项列入本机顺序切换与实播观察。这里测量的是指定外侧 ROI，不能扩大成整只脚锚点或全角色像素一致性结论。

D01/3、D02/1、D03/1 的原日志也注明实际书位置与数值提示目标有差异；追溯 JSON 保留这些原始说明。原图审阅、离线 PDF 校样与本机网页实播分别记录。

## 4. 未选 19 稿的完整提示词索引

下表对应包内原文文件；全文均已保留。各稿输入顺序、输出原文件名及完整 SHA-256 见追溯 JSON。文件摘要计入真实保存的末尾换行。

| 调用 | 包内完整提示词 | 文件字节数 | 文件 SHA-256 |
|---|---|---:|---|
| U01/1 | `prompts/u01-attempt-01.txt` | 1990 | `9a2d8b9ca3d4c5e0cd09449532e18a13618661776669d492beb07849a740256e` |
| U01/2 | `prompts/u01-attempt-02.txt` | 1336 | `343adc71c750e9c312a068fb1962354a96515d7a6510a98f9c0445f2621a6ad8` |
| U02/1 | `prompts/u02-attempt-01.txt` | 1350 | `38768e52180b18a69a50d7c4c2a60ed31422979006a5e2d491e7743f03a28afb` |
| U01/3 | `prompts/u01-attempt-03.txt` | 1057 | `3de8aa13998304534596899158a5cc62eeb5cc3b3bac9c8acde64ddec214fc99` |
| U02/2 | `prompts/u02-attempt-02.txt` | 1015 | `8787b0b255de3b041ccf9e977198630ca34b19299ed77d27796fa4ac5b8b0ce2` |
| U01/4 | `prompts/u01-attempt-04.txt` | 892 | `4b81d0221d846ca4dbbb3a01517036621709695423ffc9aa92795fd8587cad3e` |
| U05/1 | `prompts/u05-attempt-01.txt` | 1007 | `75b23488a83b5ad48a2e60aca2802c727d035cfe838963cd1513fb9f320e3004` |
| U01/5 | `prompts/u01-attempt-05.txt` | 966 | `0bdc5b9549860c9f2248c721f3a8c2fd091be15d440ed09f263233a0fc4651b4` |
| U06/1 | `prompts/u06-attempt-01.txt` | 904 | `0dafffc5e9c255d05a3ea261d85a909e30a1472532990353fcc398a6661b0a44` |
| U01/7 | `prompts/u01-attempt-07.txt` | 828 | `2bd3aee1e7867d487adf2b948965171767060447cfcc1fef297fa79822041d87` |
| U05/2 | `prompts/u05-attempt-02.txt` | 1073 | `b921737d1b3b775c530eeb4f0da3cf00395abe2e502592e7b2500e64eda7a3df` |
| U06/2 | `prompts/u06-attempt-02.txt` | 896 | `5c18dc2f31b7e74a1ebf1bb54bffa14aba32ac5b6ecfa4e8641deb54004a25ee` |
| U06/3 | `prompts/u06-attempt-03.txt` | 1033 | `78395b91a330671408598c07d873b914e3ec7abf3291465f8b1c454df173ca8e` |
| D01/1 | `prompts/d01-attempt-01.txt` | 1313 | `faaff25dff1d3fcc0ed31e39052dd6e2cc5d03fd4ec7a6968398295e5159b88b` |
| D01/2 | `prompts/d01-attempt-02.txt` | 800 | `b31561a3aa63f62874bccd2456909a253d004d90e0db2d795a7e4e2863b02f80` |
| D05/1 | `prompts/d05-attempt-01.txt` | 873 | `2cb006ba91d0ba7509d65f7273e5c0a804d635aaaab1909114bc492d37a7c500` |
| D05/2 | `prompts/d05-attempt-02.txt` | 953 | `b486ad0ffc357a04a6674a954e63964c17a34121f5358050f6fdb714cf243b49` |
| D05/3 | `prompts/d05-attempt-03.txt` | 1111 | `82a227eaee6206a15b18b5ce076455e062f36297ea60508b48c06648bf399b7f` |
| D05/4 | `prompts/d05-attempt-04.txt` | 720 | `65ece6589fdee613ee54bee16ff5b61dfae0a6e9e8537b2e1fb5ab889a2fa009` |

## 5. 选用 11 稿的完整实际提示词

以下原文来自真实调用记录；输入按实际传入顺序列出，先后位置不会改写为推测的编辑角色。原图输出仅改文件名复制入包，未修改像素。

### U01/6

**实际输入：**

- 输入 1：`generation-inputs/qiguang-c03-boundary-r01-u01-attempt-03.png`；1078590 bytes；SHA-256 `21b687b2826c02debdd1ba3cb52d896f6822327879ee09b35a0a1fbe57c40831`。

**原始输出：** `exec-f3bcc736-dff8-4322-87a6-e109c7850872.png` → `raw/qiguang-c03-boundary-r01-u01-enter-tip.png`；1100200 bytes；1086×1448 RGBA；SHA-256 `4663bb0f5e63688d8735e738c6dd8c3a5b8f6b75e7d96e9c900b78cb14f93555`。

**提示词文件：** `prompts/u01-attempt-06.txt`；SHA-256 `5a75b2eff5280d639e2c7f225bc05da667102d3189beb838bebd5f91817e71d4`。

```text
Edit this exact picture, preserving a 3:4 width-to-height ratio (width/height = 0.750000). The existing 1086x1448 canvas MUST stay 1086x1448; it must NOT become A4 or 1055x1491. Keep the entire character and the transparent margin exactly as supplied. Change just the tiny book slice at the bottom: make it narrower, to about 130 pixels, centered at x550. Keep its upper page block, gold left spine and offscreen crop. The book remains mostly below the original lower picture border, only a 20-pixel-high sliver visible. That is the complete edit: smaller WIDTH of the book slice, same character, same canvas, same original alpha. Do not move the picture border to fit the book.
```

### U02/3

**实际输入：**

- 输入 1：`raw/qiguang-c03-boundary-r01-u03-rise-boots.png`；1091488 bytes；SHA-256 `03bbaae1869a4f9346372a3b46038e6ac1bf245f02fdda5592f5b530ec0d45d5`。

**原始输出：** `exec-28685abe-a9bf-4250-ab93-15449dc1eb7d.png` → `raw/qiguang-c03-boundary-r01-u02-clear-edge.png`；1123932 bytes；1086×1448 RGBA；SHA-256 `29245a7bd7fda9eb03f8f28999274624d6cc427057b8f621eba38a86c6b69bc7`。

**提示词文件：** `prompts/u02-attempt-03.txt`；SHA-256 `d4aea0a35c8f07258173cdf1cda34624972946a54bfa0a51dda7a764e512a2b4`。

```text
Edit this transparent 3:4 portrait with only one localized prop movement. Keep the original canvas aspect and dimensions 1086 by 1448 unchanged, and keep the character exactly the same size and in exactly the same position. Move ONLY the small closed navy-and-gold book vertically downward by 104 pixels, without any change to its width, height, angle, center x, page block, gold left spine or cover. Its TOP will be around y1338, just below the boots, and its BOTTOM near y1445, just inside the existing lower edge. It is a small book about 130 px wide, with its entire body visible in the existing transparent bottom margin. Restore the small boot areas previously hidden by the book, consistent with the visible boots. Preserve face, hair, star, clothes, prepared empty hands, legs and original outer boot edges. Do not scale the whole character or change canvas shape to fit the book; use the EXISTING bottom margin. Exactly 3:4 aspect ratio with real alpha, no ground shadow, new props, background or lettering.
```

### U03/1

**实际输入：**

- 输入 1：`raw/qiguang-c03-book-r01-b01-reach.png`；1078915 bytes；SHA-256 `f0c5ed727deae8aee7beeb5db57086001dcdcbb4e73047ea31af35c58f3ef8b8`。
- 输入 2：`raw/qiguang-c03-contact-r01-t01-approach-gap.png`；1121455 bytes；SHA-256 `834830ef2527398406dff206f611305735c02b772cd7fc0ff14791083a5a083c`。

**原始输出：** `exec-48132db1-b920-4e5e-98ef-e250e66cfd27.png` → `raw/qiguang-c03-boundary-r01-u03-rise-boots.png`；1091488 bytes；1086×1448 RGBA；SHA-256 `03bbaae1869a4f9346372a3b46038e6ac1bf245f02fdda5592f5b530ec0d45d5`。

**提示词文件：** `prompts/u03-attempt-01.txt`；SHA-256 `1f7a9b3bfb358082fa9cb76084d54b6f8c7846573e01338f7a6a25d1b808d4ec`。

```text
Use case: precise-object-edit. Asset: U-AETHERIA Qiguang C03 full-body chibi animation sprite on transparent background. Image 1 is the edit target B01 and the sole authority for the character, her exact standing placement and the 1086 x 1448 canvas. Image 2 T01 is only the reference for the SMALL CLOSED BOOK. Preserve the entire character from Image 1: calm open E02 face, short dark-blue bob with pale-blue tips, star and tag on IMAGE RIGHT, moon-white gold-trimmed coat, navy shorts, thigh strap on IMAGE LEFT, both open prepared hands, legs, boots, head size, original sole baseline, all margins and colors. Do not move, rescale, crop or redesign the character. Add exactly one book with the same roughly 125-pixel width and 105-pixel height as in Image 2: navy blank front, thin gold border, gold spine on IMAGE LEFT, cream page block across the top, upright and front-facing. The book uses its own path from below the bottom of the artboard, NOT from the soles, clothing or hands. Keep book center near source x=550. No table, pocket, bag, extra hands, platform, magical effect, glow, motion trail, ground shadow, writing, labels, grid, or background. Preserve real alpha transparency.
Frame U03, BOOK RISING IN FRONT OF THE BOOTS: Place the top of the unchanged-size closed book near source y=1256 and its bottom near y=1361, center x=550. It is now fully within the fixed canvas, low down in front of the inner portions of the two boots, visibly separated from the hands which remain at the waist. The book must be IN FRONT of the legs/boots where they overlap, so its navy cover and gold border occlude the boot surface behind them. Keep the book's whole silhouette and its original perspective readable, not a thin strip or scaled-down icon. Keep the original character from Image 1 stationary; never raise the book to her waist or move the boots around it. All pixels outside the character and book remain transparent.
```

### U04/1

**实际输入：**

- 输入 1：`raw/qiguang-c03-boundary-r01-u03-rise-boots.png`；1091488 bytes；SHA-256 `03bbaae1869a4f9346372a3b46038e6ac1bf245f02fdda5592f5b530ec0d45d5`。

**原始输出：** `exec-335c3be6-b2de-4c28-9615-6cf9afb47335.png` → `raw/qiguang-c03-boundary-r01-u04-rise-shins.png`；1092935 bytes；1086×1448 RGBA；SHA-256 `96f6c32f2be7317ed4acfaa8359777b3cc2f3792ba9614e1fb415b836c4cd85b`。

**提示词文件：** `prompts/u04-attempt-01.txt`；SHA-256 `097cb7570e587a0701afd76484c0bb1c8d9ee252f770fbbd850c52d73e307662`。

```text
STRICT 3:4 portrait transparent image, original 1086x1448 artboard. Localized edit: move ONLY this small closed navy/gold book vertically UP by 75 pixels from its present location. Keep the book identical in width (~130 pixels), height (~110 pixels), angle, cream top pages, gold left spine, cover, and center x~550. Its new top is approximately y1160 and its bottom y1270, lying IN FRONT of the lower legs and upper inner boots. Book must overlap the legs/boots correctly, never go behind them. Restore any tiny boot area that becomes uncovered. Keep the character completely unchanged in position, head shape, expression, star ornament, outfit, prepared empty hands, body and boot size. Do not move the hands to the book yet. Do not resize the canvas or the character. No extra prop, label, ground or backdrop; true alpha transparency. Existing full 1086x1448 canvas, 3:4 aspect.
```

### U05/3

**实际输入：**

- 输入 1：`generation-inputs/qiguang-c03-boundary-r01-u05-attempt-01.png`；1100276 bytes；SHA-256 `80e05a9d97a42fe25475f6ffb07027228df31c324e3566294152af14ee53caed`。
- 输入 2：`raw/qiguang-c03-contact-r01-t01-approach-gap.png`；1121455 bytes；SHA-256 `834830ef2527398406dff206f611305735c02b772cd7fc0ff14791083a5a083c`。

**原始输出：** `exec-99b7044f-2dc5-4e8e-981f-40992935a2db.png` → `raw/qiguang-c03-boundary-r01-u05-rise-thighs.png`；1104498 bytes；1086×1448 RGBA；SHA-256 `cd069864ca88fb1b74b843fbee123a9d3b8404e1d712b740e67056fd045f0042`。

**提示词文件：** `prompts/u05-attempt-03.txt`；SHA-256 `20c3cece18ff6ff65ccfb84988cb2c61b8f1cface7d5ebadaffd05a7128e111b`。

```text
Edit IMAGE ONE very locally. KEEP image one's complete character body, head, navy SHORTS with their two small pale-blue rolled leg cuffs, original short leg length and boots exactly as supplied. Original transparent 1086x1448, 3:4 canvas; width/height 0.75. Do only these two changes: (1) move the hands slightly apart into the open receiving pose shown in IMAGE TWO, palms separated on either side of the book, clear space between fingertips and book, not touching; (2) narrow the small book in image one to match the 130-pixel width of image two, keeping image one's current book TOP at y1095 and its bottom near y1200 and center x550. Book remains in front of the upper legs. Image two is ONLY a hand-pose and small-book width reference. Do NOT adopt its clothes or recreate the shorts: image one's short blue trousers and original folded cuffs are already correct. Do not lengthen legs, move boots, alter head, resize canvas, add skirt, widen cuffs, add objects, text or backdrop. Preserve the original 3:4 alpha canvas.
```

### U06/4

**实际输入：**

- 输入 1：`raw/qiguang-c03-boundary-r01-u05-rise-thighs.png`；1104498 bytes；SHA-256 `cd069864ca88fb1b74b843fbee123a9d3b8404e1d712b740e67056fd045f0042`。

**原始输出：** `exec-469f3147-c0ef-4bc7-b692-c2aa75badd0e.png` → `raw/qiguang-c03-boundary-r01-u06-near-palms.png`；1101877 bytes；1086×1448 RGBA；SHA-256 `555683277a4332473253396506124fcb8e880fd2d6a5fd3dbaa7285d0b694067`。

**提示词文件：** `prompts/u06-attempt-04.txt`；SHA-256 `1260cefdea4ec26ebf3866c5ada1b483598b47b8cf52391350f78c55740bfd8f`。

```text
One localized edit to this exact transparent 3:4 image (1086x1448, width/height=0.750000): move ONLY the small closed book straight UP by 45 pixels. Keep its exact existing width, height, angle, center x, navy cover, gold left spine and cream top pages unchanged. Its top moves from about y1095 to y1050, its bottom from about y1210 to y1165. It remains in front of the shorts and thighs. Preserve the rest of the image exactly: both open hands stay separated from the book, same face/hair/star, same body scale, same jacket and front edges, same navy SHORT trousers with the two pale-blue folded leg cuffs, same leg length and boot positions. Any shorts part covered by the newly higher book remains naturally occluded. Do not redraw or widen clothing or book. No framing changes, no extended or narrower A4 canvas, no zoom, no new objects, background, shadows or lettering. Original 1086x1448 RGBA 3:4 canvas.
```

### D01/3

**实际输入：**

- 输入 1：`raw/qiguang-c03-boundary-r01-d02-descend-boots.png`；1124173 bytes；SHA-256 `facb7773ee30b7017c95d49369c6ea0c273ccb815d941bd704b069b747d6ac64`。

**原始输出：** `exec-2d86a781-7dad-40cc-9ca4-2e0c63c4ed18.png` → `raw/qiguang-c03-boundary-r01-d01-descend-thighs.png`；1131134 bytes；1086×1448 RGBA；SHA-256 `16673d043e1561be9a3022b8224176006bfcd16e6faf3ae623e77a6667e02c91`。

**提示词文件：** `prompts/d01-attempt-03.txt`；SHA-256 `b8b28e22557b4b70513b083cfeb57e94e3bf0f546270b7cf1b5544b76adb7694`。

```text
Edit this transparent 3:4 image with only one localized prop movement. Keep the original canvas dimensions 1086 by 1448 unchanged, and keep the character exactly the same size and in exactly the same position.

Move ONLY the existing closed book UP by 90 source pixels. Do not change its width, height, angle, cover design, gold spine or page block. Its top should be around y1154, with its bottom around y1269, at the same x position. The book will cover the knees and inner tops of the boots in the foreground.

All the character details must remain unchanged, especially BOTH LIGHT BLUE ROLLED SHORTS HEMS now clearly visible in this reference, the original shorts length, leg strap, white/gold coat, empty hands, face, chest pendant, belt and boots. Keep the same transparency and fixed framing. No new composition, enlarged book, resized canvas, shadow, floor or text.
```

### D02/1

**实际输入：**

- 输入 1：`raw/qiguang-c03-contact-r01-t06-fingertip-clear.png`；1117472 bytes；SHA-256 `eaf51ca049cb0768d104419a59cb062211d0ce2ee70107636ed42f7140840e22`。

**原始输出：** `exec-5458d107-27ca-4ef4-8741-f32a942772cd.png` → `raw/qiguang-c03-boundary-r01-d02-descend-boots.png`；1124173 bytes；1086×1448 RGBA；SHA-256 `facb7773ee30b7017c95d49369c6ea0c273ccb815d941bd704b069b747d6ac64`。

**提示词文件：** `prompts/d02-attempt-01.txt`；SHA-256 `9fa298261e32da9142cb2dfc95684af0fa6d0e23d52221323c81a9ef714b1d51`。

```text
STRICT 3:4. Edit this transparent 3:4 image with only one localized prop movement. Keep the original canvas aspect and dimensions 1086 by 1448 unchanged, and keep the character exactly the same size and in exactly the same position.

Move ONLY the existing closed book vertically downward by 148 pixels, without any change of book scale, width, height, perspective or rotation. The same book remains x493..630, about 137 pixels wide, with its top now at y1228 and bottom about y1343. Keep the left gold spine, navy front cover, thin gold border and pale top pages. The whole book is in front of the two boots and occludes only their inner portions; both outer boot silhouettes remain visible.

Keep both empty hands, all face and hair, body, long chest pendant, multi-buckle belt, white/gold coat panels and blue shorts with their existing light-blue rolled hems unchanged. Only reveal original clothing and thighs behind the vacated book; no skirt or shortened shorts. Do not move the character or boots, recenter, zoom, resize the canvas, widen the book, add a floor, shadow, background, text or any extra object. True transparent RGBA.
```

### D03/1

**实际输入：**

- 输入 1：`raw/qiguang-c03-boundary-r01-d02-descend-boots.png`；1124173 bytes；SHA-256 `facb7773ee30b7017c95d49369c6ea0c273ccb815d941bd704b069b747d6ac64`。

**原始输出：** `exec-24368f7b-6d50-47b3-9cc7-5251bd935eef.png` → `raw/qiguang-c03-boundary-r01-d03-near-edge.png`；1148878 bytes；1086×1448 RGBA；SHA-256 `1e8873b0013b5dbef7d7172167587525de1408f5871a0d663924bca9724d6b5a`。

**提示词文件：** `prompts/d03-attempt-01.txt`；SHA-256 `1a36a9fcae67529a12c524c193ba8dcf4d66a3cce147a33d795c21b05f22fc55`。

```text
Edit this transparent 3:4 image with only one localized prop movement. Keep the original canvas aspect and dimensions 1086 by 1448 unchanged, and keep the character exactly the same size and in exactly the same position.

Move ONLY the existing closed book vertically DOWN by 60 source pixels, with absolutely no change to the book's width, height, gold spine, dark navy cover, gold border, ivory pages, perspective or orientation. The same book stays near x493..630. Its top is now near y1302, so the full book is close to the canvas lower edge but still completely visible. Keep the book in FRONT of the boots where they overlap.

Preserve the original empty hands, face, head, hair, star ornament, long pendant, belt, white coat panels, blue shorts and LIGHT BLUE ROLLED SHORTS HEMS, legs, and both boots in their existing positions. Reveal only the existing boots behind the former book location. Do not change scale or framing, extend the canvas, enlarge the book, add scenery, ground shadows, text, fading or any effects. True RGBA transparency. One character and one unchanged book.
```

### D04/1

**实际输入：**

- 输入 1：`raw/qiguang-c03-boundary-r01-d03-near-edge.png`；1148878 bytes；SHA-256 `1e8873b0013b5dbef7d7172167587525de1408f5871a0d663924bca9724d6b5a`。

**原始输出：** `exec-b98ef803-5e17-43b0-aaec-efada4509282.png` → `raw/qiguang-c03-boundary-r01-d04-cross-edge.png`；1139729 bytes；1086×1448 RGBA；SHA-256 `de24d0d83656448fbbc1291bf022181296f33d44550dfeff3e3d15f7a833847f`。

**提示词文件：** `prompts/d04-attempt-01.txt`；SHA-256 `71b1313c5ace40a1901bc197942b4161bf99f4b058baf4788b78f4618791e64c`。

```text
STRICT 3:4, original 1086 × 1448 RGBA transparent canvas. This is a local edit, NOT a new composition. Keep the character exactly the same size, position, pose and appearance.

Move ONLY the same closed book DOWN by about 90 source pixels. Preserve its exact current width, height, perspective, left gold spine, navy cover, gold frame and ivory page block. Keep its x-position unchanged. Its TOP should now be around y1376, below the unmoved boots, and its lower part must extend OUTSIDE the bottom edge at y1448.

The existing fixed canvas bottom intentionally clips the lower portion of this full-size book. Show the top page block and upper cover, with the vertical cover edges continuing directly beyond the bottom image edge. Do NOT show the bottom gold rim, do NOT compress the book, and do NOT enlarge, shrink, recenter, pad or extend the canvas to fit it. Preserve the original empty hands, face, clothes, light-blue shorts cuffs, legs and complete boots. Keep genuine transparency and no floor, shadow, labels, effects or extra objects.
```

### D05/5

**实际输入：**

- 输入 1：`raw/qiguang-c03-boundary-r01-u01-enter-tip.png`；1100200 bytes；SHA-256 `4663bb0f5e63688d8735e738c6dd8c3a5b8f6b75e7d96e9c900b78cb14f93555`。
- 输入 2：`raw/qiguang-c03-boundary-r01-d04-cross-edge.png`；1139729 bytes；SHA-256 `de24d0d83656448fbbc1291bf022181296f33d44550dfeff3e3d15f7a833847f`。

**原始输出：** `exec-18309175-634c-4d7d-8c5c-e752dc72c0cc.png` → `raw/qiguang-c03-boundary-r01-d05-last-tip.png`；1112306 bytes；1086×1448 RGBA；SHA-256 `06b2bc5d91f2084c168f6d316248aae156bc373f8195b0370164f30b27e96350`。

**提示词文件：** `prompts/d05-attempt-05.txt`；SHA-256 `26fef4acca4bb8462083ab3bf470b1fc5c650556c2f90821aa30ac4d10af87a3`。

```text
Edit IMAGE 1 as the target. Preserve its exact 1086x1448 transparent canvas with width/height=0.750000 (3:4). Do NOT change to A4 or1055x1491. Keep IMAGE 1's head, face, hair, star ornament, clothing, belt, blue shorts with light-blue rolled cuffs, legs, boots, scale and all margins unchanged.

Change only the arm/hand pose to match IMAGE 2: the empty hands hang open at the lower sides with the palms partly upward, clearly withdrawn from the book, instead of cupped together in front of the belly. Keep the white/gold sleeve design and wrist proportions.

Keep IMAGE 1's tiny book slice at the exact same bottom boundary and vertical position; do not move it up or down. Match IMAGE 2's book width, around140 source pixels centered nearx560, with the same ivory upper page block and gold left spine. Only the top20–25-pixel-high slice remains visible at the original bottom edge; the rest stays outside the frame. IMAGE 2 supplies the withdrawn hand pose and book proportions only. One unchanged full-body character, one rigid book slice, no new framing, objects, effect, fading, shadow or text.
```
