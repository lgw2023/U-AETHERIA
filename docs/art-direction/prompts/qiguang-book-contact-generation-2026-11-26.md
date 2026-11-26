# 栖光 C03 接触中间图 R01：实际生成提示词

**日期：** 2026-11-26 · **Issue：** [#83](https://github.com/lgw2023/U-AETHERIA/issues/83)。

本轮使用 built-in imagegen 共13次，按实际调用记录输入与输出摘要。选用 T01第4稿、T02第3稿、T03/T04第1稿、T05第3稿、T06第1稿。生成图未裁切、重居中、重采样、拼贴或清理alpha；原始PNG字节复制到仓库外交付包。

四张旧端点P00/B01/B02/B05的已验收摘要保留，见[制作brief](../qiguang-book-contact-production-brief.md)；实际美术与工具状态见[阶段报告](../../quality/qiguang-book-contact-c03-r01-2026-11-26.md)。本记录的像素数和输入约束是制作要求，不是对输出精确一致性的保证。来源均承接项目已验收素材；没有新增素材公开发行资格结论。

## 调用与选稿

| 调用 | 输入 | 选用 | 输出bytes / SHA-256 |
|---|---|---|---|
| T03/1 | qiguang-c03-book-r01-b02-catch-low.png | 选稿 | 1070054 / `07054b8b7f0c8676104f2360a622eb9388c6f258c068d3558522ecb002b99361` |
| T04/1 | qiguang-c03-book-r01-b02-catch-low.png | 选稿 | 1070905 / `534326da55cf42a1e66c53309c8de02758f1d5c6de541962cb1c6d7308240358` |
| T02/1 | qiguang-c03-contact-r01-t03-grip-occlusion.png | 未选 / 中间稿 | 1084070 / `cc54e8abf39bf34e03961f50b84526c469f4fd6e9ca4426d10c3fd2fde8fe046` |
| T05/1 | qiguang-c03-contact-r01-t04-lower-held.png | 未选 / 中间稿 | 1072159 / `fcdab75b81247655f0469e33fbe15df4e7349dcfeff23874e278986518433bb1` |
| T02/2 | qiguang-c03-book-r01-b02-catch-low.png | 未选 / 中间稿 | 1078881 / `0e59b8005da53035e03b1817f167a406f949a041cf1f02127395e45ee2bbc33c` |
| T05/2 | T05/1、qiguang-c03-keyposes-r01-p00-idle-e02.png | 未选 / 中间稿 | 1098105 / `20b3b8d35e09e2b19a683702fb47fb9e8953d406af940a28a62e0e6978c6d440` |
| T02/3 | T02/2、qiguang-c03-book-r01-b02-catch-low.png | 选稿 | 1102872 / `a382dfa877206581b823c753b37fa8cf3d5fbb1546d3f71c13dcc113581d51dd` |
| T05/3 | T05/2、qiguang-c03-keyposes-r01-p00-idle-e02.png | 选稿 | 1091265 / `ab5cccc24e512baeaba73598318583b75f17821add8912d230a6fcd6bdcd9088` |
| T01/1 | qiguang-c03-contact-r01-t02-first-touch.png | 未选 / 中间稿 | 1131775 / `f9c026cb06e999430832af4df0ea0364c399c5719aca694421d28b95db384b23` |
| T06/1 | qiguang-c03-contact-r01-t05-support-release.png | 选稿 | 1117472 / `eaf51ca049cb0768d104419a59cb062211d0ce2ee70107636ed42f7140840e22` |
| T01/2 | T01/1、qiguang-c03-keyposes-r01-p00-idle-e02.png | 未选 / 中间稿 | 1104637 / `c86cd47eeba37620cb6ce70fa77c81164f67d521d3c5a7d86fdf84855072125c` |
| T01/3 | T01/2、qiguang-c03-book-r01-b01-reach.png | 未选 / 中间稿 | 1124469 / `f0da630e26f3bf28cdc78f64480590d3660dea9401fb721beec025345f1158e0` |
| T01/4 | qiguang-c03-book-r01-b01-reach.png、qiguang-c03-book-r01-b02-catch-low.png | 选稿 | 1121455 / `834830ef2527398406dff206f611305735c02b772cd7fc0ff14791083a5a083c` |

T01前3稿因衣装与站位偏移弃选，第4稿重新以B01原件+B02书形制作。T02两次修订接触与书宽；T05两次修订新露出的衣装与裤长。T06实际表现为双手已离开并回撤，不标成仍贴边。书体完整来源与最终离场路径继续未指定。

## T03/1

接触或下降关系初审成立，进入两档校样。

**输入摘要：**

- `qiguang-c03-book-r01-b02-catch-low.png`：`737ed5e7fb0f6f14aedd00d1d31541d2a6c43a50041657badbfd421aced69c10`。

```text
Use case: precise-object-edit. Asset: U-AETHERIA Qiguang C03 transparent full-body chibi animation frame. Input 1 is the accepted B02 sprite, the edit target and sole authority for identity, canvas, outfit and book. Keep the exact original 1086 x 1448 RGBA transparent canvas, full character, placement, scale, head shape, calm open E02 face, dark-blue short bob, star and hanging tag on IMAGE RIGHT, waist belt with four gold buttons, long chest pendant, shorts, coat panels, thigh strap, legs and two boots. Preserve the original margins and boot sole baseline. Only change the forearms/hands/book region requested below; do not redraw or rescale the whole character. The same small closed book must keep its exact width and height: blank navy cover, thin gold border, gold spine on IMAGE LEFT, cream page block along the top. Never enlarge it, open it, add writing, extra fingers, furniture, a bag, glow, motion marks, shadows on a ground plane, text, labels, panels, or a background. Render one complete sprite with genuine alpha transparency, not checkerboard pixels.
Frame T03, just before B02's firm hold: keep the book at the SAME low position and orientation as the input. Edit the IMAGE LEFT hand (character's right hand) so the index and middle fingertips visibly curl around the gold spine and overlap the front cover's LEFT gold border by a small amount; their skin must be in front of the border, interrupting the border at the two contact spots, with the fingers not yet fully clenched. Keep the palm at the same side of the spine. The IMAGE RIGHT hand begins to bear the book's weight from UNDER the bottom-right edge, its thumb gently overlapping the bottom-right cover corner. Show a clear progression from fingertip contact to partial wrap, with readable separate finger silhouettes and correct front/back occlusion. Do not merely move the book or leave the original B02 hand unchanged. Keep head and boots strictly aligned to the input.
```

## T04/1

接触或下降关系初审成立，进入两档校样。

**输入摘要：**

- `qiguang-c03-book-r01-b02-catch-low.png`：`737ed5e7fb0f6f14aedd00d1d31541d2a6c43a50041657badbfd421aced69c10`。

```text
Use case: precise-object-edit. Asset: U-AETHERIA Qiguang C03 transparent full-body chibi animation frame. Input 1 is the accepted B02 sprite, the edit target and sole authority for identity, canvas, outfit and book. Keep the exact original 1086 x 1448 RGBA transparent canvas, full character, placement, scale, head shape, calm open E02 face, dark-blue short bob, star and hanging tag on IMAGE RIGHT, waist belt with four gold buttons, long chest pendant, shorts, coat panels, thigh strap, legs and two boots. Preserve the original margins and boot sole baseline. Only change the forearms/hands/book region requested below; do not redraw or rescale the whole character. The same small closed book must keep its exact width and height: blank navy cover, thin gold border, gold spine on IMAGE LEFT, cream page block along the top. Never enlarge it, open it, add writing, extra fingers, furniture, a bag, glow, motion marks, shadows on a ground plane, text, labels, panels, or a background. Render one complete sprite with genuine alpha transparency, not checkerboard pixels.
Frame T04, first lowering step from B02: move the SAME small closed book DOWN by about 30 source pixels, no sideways move, rotation or scale change. Both hands follow it downward with natural slight adjustments to elbows, wrists and sleeve folds. The IMAGE LEFT hand still securely contacts the left gold spine with its fingers wrapping in front; the IMAGE RIGHT hand still supports the bottom-right edge from underneath with the thumb on the lower cover corner. Maintain BOTH contacts, neither hand released yet. The book is fully visible and intact, its bottom a little farther down over the upper thighs; it does not cover the boots. Keep belt, chest pendant, body, head, hair, legs and boots stationary with original proportions. This is a lowered held book, not a resized book or a lower whole character.
```

## T02/1

书体变宽、左移，左指尖仍有缝；首次接触不成立。

**输入摘要：**

- `qiguang-c03-contact-r01-t03-grip-occlusion.png`：`07054b8b7f0c8676104f2360a622eb9388c6f258c068d3558522ecb002b99361`。

```text
Use case: precise-object-edit. U-AETHERIA Qiguang C03 transparent full-body sprite. Input 1 is the edit target and exact visual authority. Preserve the 1086 x 1448 RGBA canvas, original full-body placement and scale, head, calm E02 face and eyes, blue short hair, star/tag on IMAGE RIGHT, four-button belt, chest pendant, coat, shorts, thigh strap, legs, both boots and original sole baseline. Keep the same SMALL CLOSED navy book, its existing width and height, gold front border and IMAGE LEFT spine, cream top page block. Do not zoom or crop. Change only the hands, forearms and book relationship described below. No scenery, table, bag, extra objects, lettering, ground shadow, glow, motion trails, extra fingers or limbs. One complete sprite on genuine alpha transparency.
Frame T02: rewind this partial grip to the FIRST LIGHT FINGERTIP CONTACT. Lower the same book only about 12 source pixels, retaining size and orientation. IMAGE LEFT hand is open, palm held visibly away from the cover: only the tip of its index finger just touches the OUTER LEFT gold spine; the other fingers are slightly open and separated from the front cover, so they no longer cover the left gold border. IMAGE RIGHT hand is open below the bottom-right edge: only the two upturned fingertips lightly touch the UNDERSIDE of the book, while its palm remains a little below and its thumb is away from the cover. Both front gold border lines should be almost fully visible, unlike the input grip. Make the contact points anatomically clear and the open palms readable. Preserve torso/head/feet exactly in place.
```

## T05/1

松托关系成立，露出衣装变为大片深色裙状。

**输入摘要：**

- `qiguang-c03-contact-r01-t04-lower-held.png`：`534326da55cf42a1e66c53309c8de02758f1d5c6de541962cb1c6d7308240358`。

```text
Use case: precise-object-edit. U-AETHERIA Qiguang C03 transparent full-body sprite. Input 1 is the edit target and exact visual authority. Preserve the 1086 x 1448 RGBA canvas, original full-body placement and scale, head, calm E02 face and eyes, blue short hair, star/tag on IMAGE RIGHT, four-button belt, chest pendant, coat, shorts, thigh strap, legs, both boots and original sole baseline. Keep the same SMALL CLOSED navy book, its existing width and height, gold front border and IMAGE LEFT spine, cream top page block. Do not zoom or crop. Change only the hands, forearms and book relationship described below. No scenery, table, bag, extra objects, lettering, ground shadow, glow, motion trails, extra fingers or limbs. One complete sprite on genuine alpha transparency.
Frame T05: release the supporting hand FIRST while the other hand retains the final contact. Lower the same book a further 18 source pixels, with unchanged size and orientation. IMAGE RIGHT hand (character's left, previously under the book) opens and retracts RIGHTWARD and slightly DOWN so there is a clearly visible 15–20 source-pixel gap between all its fingertips/thumb and the book's lower/right edge. Its empty palm faces up and inward. IMAGE LEFT hand (character's right) is no longer clenching: keep just the index/middle finger pads lightly touching the outer left gold spine; other fingers loosen, with less occlusion than the input. Do NOT detach both hands yet. The book remains fully visible and at least these IMAGE LEFT fingertips still actually contact it. Both boots and the body's standing baseline stay unmoved; only wrists/forearms adjust naturally.
```

## T02/2

首次接触成立，书体仍略宽，继续做尺寸修订。

**输入摘要：**

- `qiguang-c03-book-r01-b02-catch-low.png`：`737ed5e7fb0f6f14aedd00d1d31541d2a6c43a50041657badbfd421aced69c10`。

```text
Use case: precise-object-edit. Edit this accepted Qiguang B02 full-body transparent chibi sprite into the very first fingertip contact. Keep the original 1086x1448 RGBA canvas and every part of the character fixed in size/position, especially head/face/hair/star, four-button belt, chest pendant, white-and-gold split front coat panels, BLUE SHORTS with their middle seam and separate leg openings, thigh strap, legs and boots. KEEP THE BOOK EXACTLY WHERE IT IS, with precisely the input's width, height, top page block, gold left spine and cover border. Do not move, enlarge, redesign or rotate the book.
ONLY edit the two hands and minimally their wrists. IMAGE LEFT hand: open the curled fingers away from the spine; extend just ONE index fingertip so its pad makes a small unmistakable point contact on the OUTSIDE of the left gold spine. The palm and the other fingers remain open and outside the cover. IMAGE RIGHT hand: lower/open the palm slightly so just TWO upturned fingertips lightly touch the underside of the bottom-right book edge; its thumb no longer lies across the navy cover. Do not place a fully cupped palm flush under the whole edge. Show fingertip contact rather than a grip. The book's left front border should remain almost fully visible with only minimal fingertip interruption. Keep exact original clothes in every newly exposed patch; no dark skirt, no missing white-gold coat panels. One whole character, genuine transparent alpha; no labels or extra objects.
```

## T05/2

白金边和短裤恢复，但裤脚过高、短裤变短。

**输入摘要：**

- `T05/1`：`fcdab75b81247655f0469e33fbe15df4e7349dcfeff23874e278986518433bb1`。
- `qiguang-c03-keyposes-r01-p00-idle-e02.png`：`e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`。

```text
Use case: precise-object-edit. Input 1 is the edit target T05 release frame. Input 2 is the accepted P00 clothing reference ONLY. Keep input 1's exact 1086x1448 RGBA canvas, character scale, head, face, hair, feet, current LOW book, book size/position, current IMAGE LEFT fingertips touching the gold spine, and IMAGE RIGHT hand visibly detached from the book. DO NOT change those successful hand/book contact relationships.
Correct ONLY the visible outfit below the four-button waist belt in input 1: it wrongly became a broad plain dark skirt panel. Restore the costume from input 2: fitted BLUE SHORTS with a central seam and TWO SEPARATE SHORT LEG OPENINGS, plus the split MOON-WHITE FRONT COAT PANELS along both hips, with the same thin GOLD vertical and cross trim. The book covers the CENTER of the upper thighs, but the moon-white gold-trim panels remain visible to the LEFT and RIGHT of it and above the thighs, following the occlusion of hands and book. Retain the original long navy/gold outer coat tails and left-image thigh strap, belt and pendant. No skirt, no extra belt, no missing white panel, no change to the low book or detached supporting palm. Preserve alpha transparency, original full-body placement and boot baseline. No text, scenery or extra object.
```

## T02/3

接触或下降关系初审成立，进入两档校样。

**输入摘要：**

- `T02/2`：`0e59b8005da53035e03b1817f167a406f949a041cf1f02127395e45ee2bbc33c`。
- `qiguang-c03-book-r01-b02-catch-low.png`：`737ed5e7fb0f6f14aedd00d1d31541d2a6c43a50041657badbfd421aced69c10`。

```text
Use case: precise-object-edit. Input 1 is the edit target T02 with successful FIRST fingertip contact. Input 2 is accepted B02, a BOOK GEOMETRY reference only. Preserve input 1's exact 1086x1448 transparent canvas, entire character, calm face, head/hair/star, clothing, boots and standing placement. Keep the successful open-hand contact semantics: image-left index fingertip touching the gold spine, image-right two fingertips touching below the book, palms not gripping.
Make ONE small correction: the book in input 1 is a little too wide and its left spine sits too far left. Narrow the same closed book horizontally by about 10 SOURCE PIXELS (roughly 7 percent), moving ONLY its LEFT spine/front-left border inward to the right while keeping its RIGHT edge, TOP and BOTTOM fixed. Match the book's width and thin gold border to input 2. Extend the image-left index fingertip just enough to keep actual point contact with the newly positioned spine. Keep the image-right fingertip support in place. No new decoration or inner frame; preserve cream top pages. Do not enlarge, lower or move the whole character, shorten shorts, alter the expression or add anything. Genuine alpha transparency, single full-body sprite.
```

## T05/3

接触或下降关系初审成立，进入两档校样。

**输入摘要：**

- `T05/2`：`20b3b8d35e09e2b19a683702fb47fb9e8953d406af940a28a62e0e6978c6d440`。
- `qiguang-c03-keyposes-r01-p00-idle-e02.png`：`e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`。

```text
Use case: precise-object-edit. Input 1 is the T05 target. Input 2 is the accepted P00 reference for ORIGINAL SHORTS LENGTH only. Preserve target 1's 1086x1448 transparent canvas, whole character position, face/head/hair, costume colors, belt and pendant, white-gold front coat panels, long coat tails, boots and soles. Keep the low book and BOTH HANDS EXACTLY as they are: image-left hand still contacts its spine, image-right palm separated by a gap. Do not move or resize the book.
Correct only the shorts: target 1 incorrectly shortened the blue shorts so both pale-blue cuffs sit ABOVE the book's top page block. Lengthen BOTH BLUE SHORT LEGS downward about 35–40 source pixels to the original P00 hem level. Their lower inner portions are naturally OCCLUDED BEHIND THE LOW BOOK; do not draw cuff lines on the book. Only narrow outer portions of the original-length cuffs can be visible beside the book, near the upper thighs and just above the image-left thigh strap. Above the book should be continuous blue shorts and the central fly seam, NOT two high horizontal leg-opening cuffs. Retain the correct original skin/shorts division and matching leg length. Do not create a skirt, repaint the white panels or change any hands/book. One full-body sprite, genuine alpha transparency, no background/text/extra props.
```

## T01/1

双掌留隙成立，新露出前衣摆缺失为深色片。

**输入摘要：**

- `qiguang-c03-contact-r01-t02-first-touch.png`：`a382dfa877206581b823c753b37fa8cf3d5fbb1546d3f71c13dcc113581d51dd`。

```text
Use case: precise-object-edit. Edit the supplied Qiguang C03 sprite. Preserve its EXACT 1086x1448 transparent RGBA canvas, complete character scale and placement, calm open E02 face, short blue hair, right-image star/tag, pendant, belt, correct white-gold coat panels and ORIGINAL-LENGTH BLUE SHORTS, thigh strap, legs and boot sole baseline. The small CLOSED book keeps its precise width/height, blank navy face, thin gold border, left gold spine and cream top pages. Only edit the hands/wrists and book relation below. No camera/whole-body shift, redesign, shortened shorts, extra finger, floating text, furniture, bag, glow, ground shadow or background.
Create T01, the instant BEFORE fingertip contact. Keep the complete book exactly in its present position and size. Open both hands toward the book but give BOTH hands a clearly visible 15–20 source-pixel gap from it. IMAGE LEFT hand retracts slightly to the LEFT, the previously pointing index finger now gently bends to an open receiving cup with the other fingers, palm facing the spine; no fingertip touches or overlaps the gold spine/front border. IMAGE RIGHT hand retracts a little RIGHT and DOWN, remaining an open upturned receiving palm below the lower-right book corner; all fingertips and the thumb are separated from the book by a clear gap. Draw the full unbroken gold edge and complete book, with natural fingers and wrist anatomy. This is a book positioned between two open approaching hands, no contact yet. Do not make part of the book vanish or change the outfit behind it.
```

## T06/1

双手已离开并开始回撤，间隙比初始小幅离边目标更大；按实际末帧记录。

**输入摘要：**

- `qiguang-c03-contact-r01-t05-support-release.png`：`ab5cccc24e512baeaba73598318583b75f17821add8912d230a6fcd6bdcd9088`。

```text
Use case: precise-object-edit. Edit the supplied Qiguang C03 sprite. Preserve its EXACT 1086x1448 transparent RGBA canvas, complete character scale and placement, calm open E02 face, short blue hair, right-image star/tag, pendant, belt, correct white-gold coat panels and ORIGINAL-LENGTH BLUE SHORTS, thigh strap, legs and boot sole baseline. The small CLOSED book keeps its precise width/height, blank navy face, thin gold border, left gold spine and cream top pages. Only edit the hands/wrists and book relation below. No camera/whole-body shift, redesign, shortened shorts, extra finger, floating text, furniture, bag, glow, ground shadow or background.
Create T06, the moment the LAST fingertip has just detached. The input's IMAGE RIGHT supporting hand is already released; keep it empty and move it slightly farther right/down. Now lift the IMAGE LEFT fingertips OFF the left gold spine and open that hand toward the left/down, so there is a clear 15–20 source-pixel gap between the closest fingertip and the spine. BOTH hands must now be wholly separated from the book with no skin overlapping or touching any edge. Keep the SAME complete closed book, moving it only 8–10 source pixels DOWN with no lateral/size change. It remains fully drawn in the low position, in front of the thighs, while both hands start to retract outward toward the accepted open-hand release gesture. Keep the gold border uninterrupted where the fingers used to touch. Preserve corrected original-length shorts with their lower parts occluded behind the book, not short high cuffs above the pages. Keep face/head/body/feet still; do not remove the book, invent a support surface or add motion marks.
```

## T01/2

前衣摆、短裤卷边和腿带均偏低，衣装拉长。

**输入摘要：**

- `T01/1`：`f9c026cb06e999430832af4df0ea0364c399c5719aca694421d28b95db384b23`。
- `qiguang-c03-keyposes-r01-p00-idle-e02.png`：`e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`。

```text
Use case: precise-object-edit. Input 1 is the T01 edit target with the correct TWO OPEN HANDS SEPARATED FROM THE BOOK. Input 2 is P00, the original COSTUME reference only. Keep target 1's 1086x1448 RGBA canvas, full-body placement and scale, entire head/face/hair/star, belt/pendant, legs/boots, and the current book and hands EXACTLY in place. Both hands must retain their visible gaps from the book, with no added fingertip contact.
Fix ONLY the newly exposed front coat fabric around the book: target 1 accidentally lost its moon-white and gold-trim split front coat panels and shows a broad plain navy skirt-like patch. Restore the original two MOON-WHITE FRONT COAT PANELS from input 2, on the LEFT and RIGHT sides of the book, running from the belt side down to the original upper-thigh hem, with the original slender vertical and cross GOLD trim. Hands/book correctly occlude the portions behind them. Preserve the blue SHORTS underneath at their original full length, with two separate leg openings and pale-blue cuffs at the ORIGINAL P00 thigh level, never high cuffs above the book. The book covers the central shorts but cannot erase both side coat panels. Keep the long navy/gold outer coat tails and the image-left thigh strap unchanged. No skirt, no extra belt, no redraw of hands or book. Single complete sprite, genuine transparent alpha, no text/background/extra prop.
```

## T01/3

修正仍未回基准，靴底1335对B01 1325，弃连续修订链。

**输入摘要：**

- `T01/2`：`c86cd47eeba37620cb6ce70fa77c81164f67d521d3c5a7d86fdf84855072125c`。
- `qiguang-c03-book-r01-b01-reach.png`：`f0c5ed727deae8aee7beeb5db57086001dcdcbb4e73047ea31af35c58f3ef8b8`。

```text
Use case: precise-object-edit. Input 1 is T01, the edit target. Input 2 is accepted B01, the authoritative LOWER-COSTUME/LEG geometry reference. Keep input 1's exact 1086x1448 transparent RGBA canvas, head/face/hair, four-button belt, pendant, book, open hands and BOTH visible gaps between hands and book. Do not move the book, hands, head or boot soles.
Correct the vertical geometry of the lower costume only: input 1 lengthened the coat panels and shorts, and moved the thigh strap down. Restore all three to their ORIGINAL positions from input 2. Shorten the white/gold FRONT COAT PANELS upward so their bottom edges return to about source y1090–1100, not y1135. Raise the blue shorts' pale-blue cuffs to that same ORIGINAL upper-thigh level, about y1090–1100; the central part is hidden BEHIND the book. Move the IMAGE LEFT thigh strap upward about 30 source pixels to the original B01 position immediately below the shorts hem, near y1110–1130, leaving the original bare-thigh length down to the fixed boot tops. Restore the original angled/tapered shape of the white panels rather than elongated vertical rectangles. Keep the navy/gold long outer coat tails where they are in the original reference. Skin fills the newly exposed lower-thigh area naturally. No extra seam/strap/belt, no hand or book edits, no book contact, no whole-character scaling or repositioning. One full-body sprite, no text or background, preserve genuine transparency.
```

## T01/4

从B01原件和B02书形参考重新制作；双掌留隙、衣装回近基准，书体稍向画面左侧。

**输入摘要：**

- `qiguang-c03-book-r01-b01-reach.png`：`f0c5ed727deae8aee7beeb5db57086001dcdcbb4e73047ea31af35c58f3ef8b8`。
- `qiguang-c03-book-r01-b02-catch-low.png`：`737ed5e7fb0f6f14aedd00d1d31541d2a6c43a50041657badbfd421aced69c10`。

```text
Use case: precise-object-edit. Image 1 is the ORIGINAL accepted B01 empty receiving-hand sprite: THIS is the EDIT TARGET, preserve its exact character and outfit. Image 2 is accepted B02: use ONLY its small closed book as the object reference. Produce T01 pre-contact.
Keep image 1's exact 1086x1448 RGBA transparent canvas, all head/hair/face/star pixels visually fixed, belt and chest pendant, white-and-gold coat panels with their original hem length, original blue shorts and leg-opening height, image-left thigh strap, bare thigh length, legs and both boots/sole baseline. Do not alter body height, head size, or any garment's length. In particular KEEP the original MOON-WHITE GOLD-TRIM FRONT COAT PANELS visible on BOTH sides of the book; never turn them into a plain navy skirt.
Place the complete SMALL CLOSED book from image 2 at its same low position/size between the two palms: upright blank navy cover, thin gold outline, gold spine on IMAGE LEFT, cream top pages, about the same narrow width as in B02. To keep it PRE-CONTACT, open/retract image 1's IMAGE LEFT hand just a little left (about 25 source pixels), and IMAGE RIGHT upturned palm slightly right/down, until both hands have a visible 15–20 source-pixel air gap from the nearest book edge. The hands form relaxed receiving cups, no pointing or gripping, and NO finger/thumb touches or covers the book. Only hands/wrists and the added book differ from image 1. Retain the complete original costume in all exposed patches and the same untouched legs/boots. One full-body sprite, genuine transparency; no text, furniture, bag, magic, shadow plane, motion marks, other objects or extra fingers.
```
