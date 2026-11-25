# 栖光首轮母版实际生成记录（C01 → C03）

**日期：** 2026-11-25 · **基线：** `3cc280146bb0a213ca71527690321fd5ad0978e9` · **Issue：** [#61](https://github.com/lgw2023/U-AETHERIA/issues/61)

使用内置 `image_gen`，三次均指定 `transparent_background: true`。下文为实际提交的 prompt 原文，不是后补的理想规格。出图原件均独立交付，未缩放、抠图或修改 alpha；实际输出均为 1086 × 1448 RGBA PNG。

两张参考已由本会话实际查看。REF-01 为短发基础装主参考，REF-02 用于核对脸部、星饰和服装配色；输入为用户上传副本，摘要与 Release 原件分别登记于[参考清单](../qiguang-reference-assets.json)。候选与文件摘要、修改原因、审阅结果见[母版记录](../../quality/qiguang-master-candidate-2026-11-25.md)。

C03 prompt 中的 “approved direction” 仅表示 C02 已被本轮审阅选作构图修订的底图，不表示项目正式母版或 OD-041 已冻结。

## C01 · 首次生成

**图像输入顺序：** REF-01 上传副本、REF-02 上传副本。

```text
Use case: stylized-concept.
Asset type: U-AETHERIA Qiguang female desktop companion, first full-body chibi master candidate C01, calm expression E02.

Input image roles: Image 1 (qiguang female companion design specification poster, short bob in the front/side/back views) is the PRIMARY character, hairstyle, base outfit, and approximately TWO-HEADS-TALL chibi reference. Image 2 (character design and project update board, long wavy back hair) is SUPPORTING reference ONLY for face, purple-to-gold iris, star accessory, and outfit color. Faithfully translate the identified SAME female character into one clean new chibi asset.

Generate exactly ONE centered, front-facing, full-body standing female chibi, about 2 heads tall. Soft round cheeks and a small rounded chin; large relaxed open eyes with upper irises purple and lower irises golden amber, visible defined lashes, tiny NEUTRAL CLOSED mouth and relaxed brows, calm attentive expression, no added emotion symbols. Keep her character recognizably the same as the images.

Hair: REF-01 ink-blue short rounded bob ending at the neck, separated bangs, a few soft curled tips with mist-blue inner strands, and one curved ahoge. No waist-length hair. Gold star ornament with a narrow pale gold-edged hanging tag/ribbon on the VIEWER'S RIGHT temple (character's own LEFT), clearly readable at small size.

Base clothing precisely follows REF-01 front-view clothing: moon-white cape-like outer garment with dark navy shoulder edges and cuffs and restrained thin gold trim, white inner top, small gold chest ornament, a dark belt, blue SHORTS clearly separated from the outer garment, narrow dark thigh band on VIEWER'S LEFT thigh (character's own RIGHT), dark short ankle boots with restrained gold details. Compact chibi body, naturally relaxed lowered arms and small open resting hands; both feet planted on the same baseline. Preserve the simple asymmetry and the large light/dark clothing divisions. Simplify tiny embroidery to readable minimal marks, do not add costume pieces.

Style: polished clean 2D anime game character art matched to the provided chibi examples, precise smooth silhouette, controlled fine linework, softly shaded broad color areas, gentle even neutral lighting. Palette guided by REF-01: ink blue #3F445F, mist blue-gray #A2ADC4, moon white #F3F0F1, amber #E7D1BD, star gold #FDD489. Retain the reference's cool blue hair, warm eyes, and cream-gold accents.

Composition: portrait 3:4 transparent canvas, ideally 744 x 992 pixels or a larger exact 3:4 canvas. Full character including the ahoge, star ribbons, hands and both soles fits safely inside. Top of ahoge about y=6% of canvas, bottom of soles about y=92%; midpoint of foot contact x=50%. Main silhouette approximately x=12% to 88%, with transparent breathing room on every side. Do not crop or stretch the character.

Background: genuinely transparent alpha everywhere outside the character, including gaps between arms and body and between the legs. Only character pixels. No ground shadow, no scenery, no solid fill, no baked checkerboard, no glow, no border, no lettering, no logo, no poster, no labels, no watermark, no pet/animal, no book, no handheld object. This is a single E02 master asset, not a contact sheet or multi-view board.
```

## C02 · 两头身比例修订

**图像输入顺序：** C01 原始生成图、REF-01 上传副本、REF-02 上传副本。

```text
Use case: identity-preserve.
Asset type: U-AETHERIA Qiguang full-body chibi master C02, a targeted proportion correction of C01.

Input roles: Image 1 is the EDIT TARGET, the transparent C01 full-body character. Image 2 is the PRIMARY original official short-haired character/reference sheet. Image 3 is supporting official reference only. Preserve the C01 character's exact identity, short bob haircut, purple-over-gold eyes, face shape and E02 calm neutral closed mouth, color palette, base costume pieces and asymmetric accessory sides.

Required correction: C01 is too tall and long-legged. Redraw it as a compact approximately TWO-HEADS-TALL desktop chibi like the small chibi figures in Image 2, with a much more dominant broad head and a short compact torso and short legs. This is a cute fully clothed female fantasy companion. Do not merely squash or vertically stretch the old pixels. Reconstruct the shortened body cleanly, keeping anatomically coherent relaxed small hands and equal grounded feet.

Proportion and layout guide for the complete NEW rendering: use the same portrait 3:4 canvas. Highest point of curved ahoge around 6% canvas height. Main hair crown around 12% height, rounded chin around 53% height, shoulders immediately below, waist around 68%, shorts hem around 76%, small bare knees/legs around 78–85%, dark ankle boots ending with both soles around 92%. Thus the hair-crown-to-chin head block is roughly half the hair-crown-to-feet figure. Make the head about 70% of canvas width, balanced and centered, not a narrow elongated head. Keep both foot contacts centered around x=50% on one horizontal baseline. All parts remain inside x=6–94%, y=4–96%, with clear transparent margins.

Identity invariants: rounded cheeks and small rounded chin; large open relaxed attentive eyes, purple upper iris and amber-gold lower iris; no smile or extra emotion marks; ink-blue neck-length bob with lighter mist-blue curled ends and one curved ahoge; exactly the same gold star and narrow hanging tag on VIEWER RIGHT (her own left); thigh band VIEWER LEFT (her own right).

Costume invariants: moon-white cape outer garment, dark navy shoulder edging and cuffs, thin gold trim and small gold chest ornament; white inner top, dark belt, clearly visible blue SHORTS, dark short boots. Shorten proportions of the existing outfit with the body, keep compact silhouette and simplify tiny gold marks only as needed for a readable 186x248 desktop view. Arms relaxed down, hands near the shorts, empty hands. Preserve the high quality clean anime linework and restrained soft shading of C01, with even neutral illumination.

Transparent output: actual RGBA alpha, character interior fully opaque, only antialiased boundary pixels semitransparent; absolutely clean fully transparent empty margins and transparent gaps between body parts. No floating particles, no edge glow, no ghost pixels, no baked backdrop or checkerboard, no ground shadow, no text or labels, no panel or watermark. Exactly one character and one frame.
```

## C03 · 整体位置修订

**图像输入顺序：** C02 原始生成图。

```text
Use case: precise-object-edit.
Asset type: Qiguang transparent chibi master C03; only a framing correction to the supplied C02.

The input image is the approved direction for the character identity, short bob hair, face, neutral E02 mouth, purple-over-gold eyes, very compact approximately two-heads-tall proportions, clothing, colors, star on viewer right and thigh band on viewer left. KEEP all of that unchanged. Keep the same exact head size and width, body length, overall scale, costume, linework and pose.

Only move the WHOLE existing character UP by approximately 3% of the image height on the SAME portrait 3:4 transparent canvas. Current soles are near y=95%; the corrected soles must be near y=92%. Current highest ahoge is near y=9.6%; it should become near y=6.5%. Maintain left/right centering and equal ground contact. Do not crop, zoom, resize, extend the hair, elongate the body, change the expression, add details, or redesign any part. Preserve the whole figure and all transparent margins.

Render genuinely transparent alpha outside the character and in all interior gaps, no ground shadow, no surrounding marks or background. Preserve opaque material interiors with clean antialiased edges; remove any isolated faint fringe speckles outside the character. There must be no visible residue on light, dark, gray or checkerboard backdrops. Exactly one full-body calm character, no lettering, no watermark, no layout.
```
