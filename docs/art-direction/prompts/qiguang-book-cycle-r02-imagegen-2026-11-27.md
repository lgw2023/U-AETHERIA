# 栖光 C03 R02 补帧：真实 imagegen 制作追溯

**日期：** 2026-11-27 · **Issue：** [#92](https://github.com/lgw2023/U-AETHERIA/issues/92) · **PR：** [#93](https://github.com/lgw2023/U-AETHERIA/pull/93)。

本记录保存本轮实际调用的完整提示词、输入、原始输出和选弃理由。制作规格归[brief](../qiguang-book-cycle-r02-production-brief.md)，实际图稿、离线与本机状态归[阶段报告](../../quality/qiguang-book-cycle-c03-r02-2026-11-26.md)。

使用内置 `image_gen.imagegen`，每次 `transparent_background=true`。本轮5次实际调用产生5张原始图：M01四稿、M02一稿。原始PNG按字节复制保存，未通过裁切、缩放、重居中、调色、alpha修补或贴片修正人物。提示词中的像素锁定是生成目标，不能作为输出逐像素一致的证据。

四参考已由本次附件与既存C03核验，输入摘要见阶段JSON。逐次原始输入回执、未选稿与完整生成日志留仓库外；本文件只记录可审阅的制作事实。

| 调用次序 | 对象 / 稿次 | 原始输出 | 尺寸 | 结果 |
|---:|---|---|---|---|
| 1 | M01 / 1 | `m01-attempt01.png` | 1055×1491 RGBA | 弃用：画布为1055×1491且人物定位/比例漂移 |
| 2 | M01 / 2 | `m01-attempt02.png` | 1086×1448 RGBA | 弃用：手指扇形过开，不是半收 |
| 3 | M02 / 1 | `m02-attempt01.png` | 1086×1448 RGBA | 选为本机审阅交付稿 |
| 4 | M01 / 3 | `m01-attempt03.png` | 1086×1448 RGBA | 弃用：曲指过度，读成松拳 |
| 5 | M01 / 4 | `m01-attempt04.png` | 1086×1448 RGBA | 选为本机审阅交付稿 |

选用 **M01第四稿** 与 **M02第一稿**，分别原字节复制为 `qiguang-c03-cycle-r02-m01-half-return.png` 与 `qiguang-c03-cycle-r02-m02-palm-bridge.png`。这是本机审阅交付选稿；最终网页实播和干净head四组尚待执行。

M01第四稿保留自然收指和侧转掌面，但肤色ROI底行比B05下垂6/7源像素，靴底比B05低2、比P00低4源像素；120 ms实际节奏需本机比较。M02闭书高度介于原两端，仍与双掌留隙，书金边顶点粗测分45/33源像素上移，靴底与U06一致。输出变化按实际审阅记录，不宣称非编辑区域逐像素锁定。

最终生成日志 `generation-log.json` 为11,737 bytes，SHA-256 `df34f0fe65b0bbdf2e8484d0351cf4dd36a3ffb66a48548d4c3d4f63d397500d`。输出名到交付路径的对应如下；selected仅表示进入本机审阅交付。

| 对象 / 稿次 | 工具原输出名 | 交付路径 |
|---|---|---|
| M01 / 1 | `exec-4bdf1c91-eacc-4d79-a9ab-53da7df346ec.png` | `discarded/m01-attempt01.png` |
| M01 / 2 | `exec-1c9888b7-a994-467c-a219-df1b0afad8bc.png` | `discarded/m01-attempt02.png` |
| M02 / 1 | `exec-1acfdb23-c072-4161-b90a-45213c2f0ac8.png` | `raw/qiguang-c03-cycle-r02-m02-palm-bridge.png` |
| M01 / 3 | `exec-05562360-9bce-40df-8794-d604e230d704.png` | `discarded/m01-attempt03.png` |
| M01 / 4 | `exec-48225823-64fb-4a44-9e75-6815a47cbbbf.png` | `raw/qiguang-c03-cycle-r02-m01-half-return.png` |

## 原始提示词与输出摘要

### 1. M01 第1稿

输入：`qiguang-c03-book-r01-b05-release.png`、`qiguang-master-c03-e02-raw.png`。

原始输出：`m01-attempt01.png`，1,135,478 bytes，SHA-256 `97f14c6e1abdfec4378cd67b68e08b0e66ec523f5b8009f446ea5a8e7eed1e4f`；1055×1491，RGBA，alpha范围0–255。

结果：弃用：画布为1055×1491且人物定位/比例漂移。

```text
Use case: precise-object-edit, animation in-between.
Asset: U-AETHERIA Qiguang C03 M01, one transparent full-body sprite.
Input 1 is the accepted B05 empty-hand released pose, the PRIMARY EDIT TARGET. Input 2 is the accepted P00 relaxed idle pose, the END-POSE REFERENCE. Both show the exact same character on a 1086 x 1448 canvas.

Create ONE anatomically clear halfway in-between pose between these two inputs. Change ONLY the lower arms, wrists, fingers and sleeves needed for this small hand-return action. Starting with input 1's palms spread outward/downward, rotate both wrists inward halfway toward input 2, let the fingers relax and curl halfway, and bring the cuffs a small distance toward the body. The hands must be EMPTY. Make the half-return distinct from both endpoints, not identical to the relaxed idle. In input 2 the hands still hang a little outward with a natural gap from the thighs; do not make fists or press the palms flat onto the thighs. Keep clean, readable, modest five-finger anatomy at chibi scale.

LOCK everything else to the source: same complete 1086 x 1448 transparent canvas, same frontal head position and scale, same giant head-to-body ratio, neutral E02 purple-over-gold eyes and closed mouth, indigo bob with the exact top curl, star/ribbon on viewer-right, same white cape/collar, gold breast star, belt, dark shorts, viewer-left thigh strap, skirt tails, legs, and two boots and their ground line. Keep the source brushwork, line width, shading, palette and lighting. Preserve the entire top curl and both boot soles with the same clear margins. Do not crop, zoom, recenter, translate the full figure, stretch, redesign clothing, add a book, add props, add labels, add a shadow or background. True transparent RGBA background.

Deliver one complete clean PNG sprite at EXACTLY 1086 x 1448 pixels. No comparison sheet.
```

### 2. M01 第2稿

输入：`qiguang-master-c03-e02-raw.png`。

原始输出：`m01-attempt02.png`，1,104,235 bytes，SHA-256 `5f15762600f0ef2ce30d8300f9a639ad8a69877ba48ed50d4ee7d9ac39ce38aa`；1086×1448，RGBA，alpha范围0–255。

结果：弃用：手指扇形过开，不是半收。

```text
Edit this exact transparent PNG in place. It is a 1086 x 1448 pixel, portrait 3:4 canvas. Keep that exact canvas, scale, placement and margins. Preserve all existing pixels outside the sleeves and hands as faithfully as possible: the face, neutral purple-and-gold eyes, mouth, complete hair including top curl, star ornament, torso, collar, belt, shorts, coat tails, legs and two boots must stay at their source coordinates.

Make a very small two-hand animation in-between called M01. Both hands remain empty. Compared with the source relaxed idle hands, turn each palm slightly more forward/outward, uncurl and spread the fingers just halfway, and move the wrists only about 8 source pixels outward. The cuffs are halfway between relaxed broad hanging sleeves and slightly lifted narrower forward sleeves. Hands remain beside the upper thighs. This is a subtle halfway relaxation from an outward open-palm pose to this idle, NOT a new standing pose, not fists, not arms touching the body. Keep identical drawing style, shading and costume. No text or extra object. Preserve actual alpha transparency. Output one complete sprite on the original EXACT 1086 x 1448 (3:4) canvas, do not fit it to a different aspect ratio.
```

### 3. M02 第1稿

输入：`qiguang-c03-boundary-r01-u06-near-palms.png`。

原始输出：`m02-attempt01.png`，1,114,513 bytes，SHA-256 `e709617d39a1531e2963d3938fc20020f4d650dae86a654d49aa5ea8943842bc`；1086×1448，RGBA，alpha范围0–255。

结果：选为本机审阅交付稿。

```text
Edit this exact transparent 1086 x 1448 PNG in place, retaining the original portrait 3:4 canvas and all character coordinates.
Create a single animation in-between for a closed book rising toward the waiting hands. The ONLY substantial change is to move the existing complete closed book straight UP by about 40 source pixels: its visible top page edge moves from about y=1070 to about y=1030, with the bottom near y=1145. Keep its original x center at about x=550, its width, gold spine on viewer-left, dark navy front cover facing the viewer, white page top and slight perspective. The book remains in front of the shorts and upper thighs, below the belt; keep it smaller than the waist width.

The book must still NOT touch either hand. Preserve the left hand's open curved receiving pose with a clear gap to the gold spine. The viewer-right hand can lower just 5 pixels to preserve the narrow air gap near the book's lower-right edge; do not close the fingers or make a grip, do not put fingers across the cover. Keep the closed book intact with no extra book or pages.

LOCK the rest of the existing sprite: exact frontal face and neutral E02 expression, eye shapes/color, head size and position, indigo hair and top curl, viewer-right gold star and ribbons, white/gold costume, collar, belt, sleeves, shorts, thigh strap, skirt tails, legs, both boots and source ground line. Keep the original linework and shading. Retain full top curl and full boot soles and source transparent margins. Do not zoom, stretch, recenter, change aspect ratio, move the whole figure, change the background or add a shadow/text. Preserve actual alpha transparency. Return ONE complete transparent sprite at EXACTLY 1086 x 1448 pixels (3:4), not a sheet.
```

### 4. M01 第3稿

输入：`m01-attempt02.png`。

原始输出：`m01-attempt03.png`，1,123,074 bytes，SHA-256 `52830c8c1d9c87c13f3aa6a2a27c146ee238c3f3f4af00eb9f8dc9d4e33efb6a`；1086×1448，RGBA，alpha范围0–255。

结果：弃用：曲指过度，读成松拳。

```text
Edit this exact 1086 x 1448 transparent sprite in place. Make ONE targeted correction to the two hands ONLY.

The current hands are too open and fan-shaped. Keep each wrist and palm center at its exact current position. On each hand, gently curl the middle, ring and little fingers halfway toward the palm and reduce the gaps between those fingers. Keep the thumb and index relaxed, softly curved. Rotate the palm just a little toward a side view so it is less directly presented to the viewer. It should read as a relaxed half-return from open hands toward idle, with clear modest five-finger anatomy; not a fist, not a claw, not gripping anything. Both hands stay empty and at the same height.

Preserve absolutely everything outside those two small hand regions: same cuffs and sleeves, head and face at identical coordinates, neutral eyes and mouth, hair curl, gold star, costume, body proportions, belt, shorts, legs and both boots. Do not redraw the whole character, do not move the arms, do not change scale or palette. Exact original portrait 3:4 1086 x 1448 canvas, original transparent alpha and margins, complete top curl and boot soles. No book, props, text, background, shadow or comparison panels. Return one transparent PNG.
```

### 5. M01 第4稿

输入：`qiguang-c03-book-r01-b05-release.png`。

原始输出：`m01-attempt04.png`，1,105,447 bytes，SHA-256 `2158d26a0779aecb4021b768f7330d29f86ad47baf7c994e0b53903406d1bf9a`；1086×1448，RGBA，alpha范围0–255。

结果：选为本机审阅交付稿。

```text
在这张原始透明 PNG 上做非常小的局部编辑，作为放书后空手回待机的中间帧。必须保留原始1086×1448像素、3:4竖幅画布，不改变人物大小或位置。

只修改两侧手掌、手指与相接袖口：以原图斜向外下的双掌为起点，让腕部略向内转，四根手指靠拢，轻轻弯曲约四分之一程。指尖依然指向外下方，能看见自然伸长的手指；手掌和手指之间不要挤成拳头，也不要扇形大张。目标是“刚开始放松收手”，不是握拳、爪形、再次摊掌或双手贴腿。手的宽度可比原图稍窄，左右袖口只轻微向自然下垂方向放松。双手始终空着。

脸部、眼睛、嘴、全部头发和呆毛、画面右侧星饰、披肩、胸饰、躯干、腰带、短裤、腿带、衣摆、双腿和双靴完全沿用原图。保持既有笔触、线条、颜色、光照。人物头顶和脚底位置严格不动。不要重画整个角色、不要缩放、裁切、移位或改变画布比例，不添加书、文字、阴影和背景。保留原有真实透明alpha和上下留白。只输出一张完整1086×1448透明PNG。
```

