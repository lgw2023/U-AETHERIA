# 栖光 C03 书本过渡 R01 实际生成提示词

**日期：** 2026-11-26 · **Issue：** [#81](https://github.com/lgw2023/U-AETHERIA/issues/81)。

本轮实际调用内置 imagegen 15 次，六张新图选入 `raw/`；P00/P03/P04 直接保留已验收原件。所有生成请求使用真实透明背景，未对图稿做裁切、缩放、拼脸、重居中或 alpha 后处理。以下是逐次真实输入与原始提示词；保持项是制作要求，不代表生成结果与母版逐像素相同。实际目视和测量见[阶段报告](../../quality/qiguang-book-transitions-c03-r01-2026-11-26.md)。

## 选稿与修订链

B01 第1稿、B02 第2稿、B03 第1稿、B04 第5稿、B05 第1稿、B06 第1稿选入。B04 第2稿作为闭书道具参考用于 B02 第2稿；后续 B04 由该低位闭书派生抬升，再修复被补错的下半身衣装，得到第5稿。B02 各次尺寸试修没有替换第2稿。所需中间输入随仓库外交付包保留，其他未选稿保留摘要与原因。

## B06/1 / selected

直接输入：P03。输出：1086 × 1448 RGBA，1,098,661 bytes，SHA-256 `ea5a4d87333e71ca00d9daf0c8a2184b53b47e3a590556ec9f9ce061d5154ccf`。

```text
Use case: identity-preserve.
Asset type: production transparent full-body Qiguang desktop chibi sprite, book-transition R01 B06 reading-gaze key pose.
Input image 1 is the edit target: the approved P03 work pose. Preserve its composition and all identity and costume details.
Change ONLY the gaze in both eyes: direct both pupils and irises naturally DOWN toward the center of the open book at her waist. Keep eyes open and readable; lower the upper eyelids only very slightly as needed to make the downward reading gaze clear. Retain violet-upper/golden-lower irises, the gentle neutral E02 mood, original tiny closed mouth, eyebrows and cheek shape. Do not make her sleepy, angry, smiling or closed-eyed. Keep head level in the identical location. Her eyes should visibly look at the page rather than straight at the viewer.
Absolutely preserve the entire raised-page-corner work pose: the viewer-left hand lifts the same page corner at the same height and angle, the viewer-right hand supports the same navy blank gold-edged open book; exact book scale, page spread, spine, cover edges, hands, sleeves, body, legs and boot locations. Preserve navy short bob and pale blue curled tips, ahoge, gold star and hanging tag on viewer RIGHT, right-thigh strap on viewer LEFT, moon-white/navy/gold cape outfit and blue shorts. No new prop, no new mark, no additional text.
Canvas/framing: keep exactly 1086 x 1448 full transparent RGBA canvas, original camera/scale and original blank margins. Ahoge near y83, crown near y198, face and chin same, boots bottom near y1323. No cropping, no resizing, no auto-recentering. Change only the eyes/gaze area. Background genuinely transparent alpha, no ground shadow or checkerboard, no labels, no watermark. Match the input's clean hand-drawn anime rendering and line weight.
```

## B04/1 / rejected-canvas

直接输入：P04。输出：1055 × 1491 RGBA，1,127,673 bytes，SHA-256 `faa41435f4282246b1ab7cd7d10f5bc24204fe7d917041cfcd6d4f2ecbc68b17`。

```text
Use case: identity-preserve.
Asset type: Qiguang C03 full-body desktop-pet book transition, B04 closed book at waist.
Input image 1 is the edit target: approved P04 open-book waiting pose.
Edit only the open book and the arms/hands necessary to close it. Show the SAME small navy blank hardcover book fully CLOSED at waist height, in the natural end pose after folding the viewer-left cover onto the viewer-right half. The closed book is approximately ONE original cover panel wide, not as wide as the original two-panel open spread. It stays just to the viewer RIGHT of her body center, approximately x540–680, y945–1040 in this 1086×1448 canvas. Show a plain navy front cover with the same fine gold border and a narrow warm-gold spine along its viewer-left edge; a thin ivory page block is visible at the top. Keep its original cover/page thickness and scale. No writing, emblem or clasp.
The character's own LEFT hand, on viewer RIGHT, continues to cup the lower-right corner from below in nearly the same support position as the input. Her own RIGHT hand, on viewer LEFT, gently rests across the top edge after closing the book; the arms bend naturally and have anatomically clear little fingers, not extra fingers. Let the book read as a closed volume, not two separate books or an open spread.
Preserve the original neutral E02 forward gaze, tiny closed mouth, full head/hair, face shape, exact head position and size, boots and feet, navy short bob with pale-blue tips, ahoge, gold star/tag on viewer RIGHT, thigh strap on viewer LEFT, moon-white cape/navy/gold outfit, shorts and boots. Do not tilt the head, change the expression, or change the body scale. Keep all costume details outside the necessary forearm occlusion.
Exactly 1086×1448 full transparent RGBA canvas with input blank margins; original full-body camera/scale; crown about y198, ahoge about y83 and boots about y1323 remain fixed. No crop, no zoom, no recentering. Genuine transparent background, no ground/shadow, labels, text, watermark or extra furniture. Clean anime linework and shaded colors identical in style to input.
```

## B04/2 / retained-reference

直接输入：P04。输出：1086 × 1448 RGBA，1,066,998 bytes，SHA-256 `e091d5ddae900e64d5c2e15c07a99f5eb38bdc851c99951307964335ca5c1ab3`。

```text
Make a minimal LOCAL EDIT of the supplied Qiguang P04 sprite to produce B04, holding the SAME book CLOSED at waist height.

Change ONLY the book and the forearms/hands needed to close it. Fold the viewer-left half of the open book across the center spine onto the viewer-right half. The resulting closed book stays over that original viewer-right half: one cover-panel wide, not the full open-spread width. Preserve its navy blank cover, thin gold border/spine, ivory pages and original thickness. Her supporting hand on viewer RIGHT remains just below the lower-right edge. The viewer-LEFT hand rests gently on the book's top edge after closing it.

Keep the entire head, face, E02 forward gaze, mouth, hair, star/tag, shoulders, body, costume below the book, legs, thigh strap and boots unchanged in position, scale, colors and detail. This is an adjacent animation key pose of the exact same sprite. No redesign or reframing. No face change.

Preserve the input's EXACT 1086 x 1448 canvas, all framing, fixed head/feet position and true alpha transparency. Do not zoom, crop, stretch, recenter, shift or redraw the character. No background, shadow, text or extra prop. One full-body transparent key pose.
```

## B02/1 / rejected-clothing

直接输入：B04/2。输出：1086 × 1448 RGBA，1,070,248 bytes，SHA-256 `00009168ce09a0bc46bc48c4fb7a79cc110b47f0e5288abe410190f3601287b7`。

```text
Make a minimal LOCAL EDIT of this Qiguang B04 closed-book waist sprite to produce B02, receiving or lowering that same closed book at a LOWER position.

Move ONLY the entire closed book and its two hands downward by about 80 source pixels. Keep the same closed book upright, same size and thickness, navy blank front cover, fine gold frame, warm-gold spine on viewer LEFT, ivory page block, and the same horizontal center. It is now held low in front of her shorts, with its lower edge just above her knees; the boots remain fully visible. Her supporting hand on viewer RIGHT still cups the book from underneath. Her hand on viewer LEFT slides from the top to gently steady its viewer-left spine/side so BOTH hands visibly receive and support it. Connect sleeves and arms naturally to the UNMOVED shoulders. The chest star and belt become more visible. This is not a huge book and not an open book.

Keep the entire head, face, relaxed forward E02 gaze, closed mouth, hair, star/tag, shoulders, torso, legs, thigh strap and boots unchanged in position, scale, colors and details. Preserve the same exact character and camera. Change only the book/forearms necessary for this low receiving pose.

Preserve the exact input 1086 x 1448 full canvas, all original blank margins and true alpha transparency. No crop, zoom, resize, recenter, whole-body shift, background, ground shadow, labels, text or additional objects. One complete transparent full-body adjacent key pose.
```

## B02/2 / selected

直接输入：P00、B04/2。输出：1086 × 1448 RGBA，1,057,102 bytes，SHA-256 `737ed5e7fb0f6f14aedd00d1d31541d2a6c43a50041657badbfd421aced69c10`。

```text
Make a minimal LOCAL EDIT of image 1 (the approved P00 neutral Qiguang sprite). Image 2 is ONLY a reference for the existing small CLOSED navy-and-gold book. Do not copy image 2's body or reconstruct the costume.

Create B02: her arms gently bend inward to receive and support that small CLOSED book LOW in front of the shorts. Place the same one-cover-width book just right of body center, about 140 pixels wide and 125 pixels tall, its top near y1000 and bottom near y1130. The viewer-RIGHT hand cups its lower-right corner from below. The viewer-LEFT hand steadies its left gold spine/side with gently curved fingers. The navy blank cover faces the viewer, the spine is on viewer LEFT, and a small ivory page block is visible on top. Same original book thickness and design as image 2. No text or emblem.

IMPORTANT: the uncovered upper body stays EXACTLY like image 1, including the original multi-part dark belt with its paired gold fasteners and four round gold buttons, chest star and long gold pendant, white blouse, cape and navy/gold trim. Do NOT substitute a simple single-buckle belt. Keep all visible clothing outside hand/book occlusion identical to image 1. No new costume design.

Keep image 1's head, face, relaxed E02 forward gaze, tiny closed mouth, hair, star/tag, shoulders, legs, asymmetric thigh strap and boots unchanged in position, scale, colors and details. Edit only the forearms and add the book. Preserve image 1's EXACT 1086 x 1448 full transparent RGBA canvas, all blank margins and original fixed feet/head placement. No crop, zoom, resize, recenter, background, shadow, labels or extra props.
```

## B01/1 / selected

直接输入：P00。输出：1086 × 1448 RGBA，1,078,915 bytes，SHA-256 `f0c5ed727deae8aee7beeb5db57086001dcdcbb4e73047ea31af35c58f3ef8b8`。

```text
Make a minimal LOCAL EDIT of this approved Qiguang P00 neutral full-body sprite to produce B01, the empty-handed preparation to RECEIVE a small book.

Change only the forearms and hands: bring both forearms gently inward and a little forward, so the hands sit low in front of the lower belt and shorts, near the body's center. The viewer-LEFT hand is slightly higher, fingers gently curved inward ready to steady a book's spine. The viewer-RIGHT palm cups upward a little lower, ready to receive a lower corner. The hands are EMPTY with a small clear gap between them. Fingers slightly curl toward that gap; do not clasp hands, make fists, wave, point, or actually add a book. Keep the hands below the belt; show the original belt hardware.

Preserve the full original costume including the dark multi-part belt and paired gold fasteners/four round buttons, the chest star and long gold pendant. Keep head, face, E02 forward gaze, mouth, hair, star/tag, shoulders, torso, legs, thigh strap and both boots unchanged in position, scale, colors and details. Only change the arm pose below the shoulders and its natural sleeve folds.

Keep the exact input 1086 x 1448 full transparent RGBA canvas, original margins, camera and head/feet placement. No crop, scale, recenter, background, ground shadow, text, symbols or extra objects. One transparent full-body key pose of the SAME character.
```

## B02/3 / rejected-canvas

直接输入：B02/2、B04/2。输出：1055 × 1491 RGBA，1,183,265 bytes，SHA-256 `2c601e96927b3d165f1b32182fcb886dfd599a6e5bfa9dea2c5beb533775ee84`。

```text
Make a very small LOCAL CORRECTION to image 1, the B02 low-held closed-book Qiguang sprite. Image 2 shows the SAME book at waist height only as its size/shape reference.

In image 1 the book was accidentally drawn about 8% too small. Enlarge ONLY the closed book to match image 2's single-cover width and height, without moving its upper-left corner. Make it approximately 138 source pixels wide and 126 pixels tall, with the gold spine starting near x500, top near y990, right edge near x638 and bottom near y1116 on the existing 1086 x 1448 canvas. Preserve its upright orientation, dark navy blank cover, thin gold border/spine and ivory page block. This is the same rigid book translated down from image 2, not a different book. Adjust only the immediately touching fingertips slightly so they still grip its left side and support the lower-right corner.

Everything else in image 1 must remain unchanged: original multi-part belt with four round gold buttons and paired gold fasteners, long chest pendant, entire outfit, forearms except contact fingertips, head, E02 eyes, hair, star/tag, legs, thigh strap, boots, camera and all coordinates. DO NOT resize the character or change the framing. Preserve the EXACT 1086 x 1448 full canvas and true transparent alpha. No background, shadow, new detail, text or labels. Only correct the book size in image 1.
```

## B02/4 / not-selected-size

直接输入：B02/2。输出：1086 × 1448 RGBA，1,093,058 bytes，SHA-256 `e8393b9742a57611d8452ba87bbadfe8ea7e0e700855b9c8c403c79d57cb7e7d`。

```text
Make a tiny local correction to the existing image: the closed book is a little too small. Increase ONLY the book's width and height by roughly eight percent, leaving its upper-left corner in place, so its right edge and lower edge extend slightly farther. Keep the same navy cover, gold border/spine and ivory pages. Slightly adjust the touching fingertips to continue supporting the book. Do not change any other area.

Everything else must remain exactly as in this image: the head, face, E02 expression, hair, star and tag, cape, original detailed belt, chest pendant, sleeves, legs, boots, pose, scale, original margins and position.

Retain the original 1086-by-1448 transparent RGBA canvas exactly. This is a local book-size correction on this existing sprite, not a newly framed illustration. Do not crop, zoom, resize, shift or recenter the character. No new object or background.
```

## B03/1 / selected

直接输入：P04。输出：1086 × 1448 RGBA，1,097,026 bytes，SHA-256 `52e0fd4a90eb11ecafd54de727a1cb27c7ab5466146ba2a8a99e6a219f5c9c67`。

```text
Make a minimal LOCAL EDIT of the supplied Qiguang P04 open-book waiting sprite to produce B03, the same book HALFWAY CLOSED.

Change only the book and its viewer-LEFT operating hand. Rotate the entire viewer-left HARDCOVER panel and the pages above it inward halfway toward the viewer-right cover, so the book forms a noticeably NARROWER V than the input. This is half-closing a whole book, not merely lifting a single page: both cream page blocks converge steeply toward the same gold spine, and the navy gold-edged hardcover panels have a clear half-open angle. The total visible spread becomes intermediate between a closed single cover and the input's wide-open two-cover spread, about two-thirds of the input spread. Keep the book's original cover height, thickness, style, navy blank cover and gold border.
The viewer-LEFT hand gently holds the upper outer corner of the folding hardcover/pages. The viewer-RIGHT supporting hand remains below the right cover, at the original waist height. No extra hand, no detached page and no writing.

Keep head, hair, E02 forward gaze, face, mouth, star/tag, shoulders, body, remaining costume, belt, legs, thigh strap, boots and their exact positions and scale unchanged. The body must stay as the same adjacent sprite frame. Preserve the exact original 1086 x 1448 full transparent canvas, original blank margins and alpha. No crop, zoom, resize, recenter, background, shadow, text or extra prop.
```

## B04/3 / retained-intermediate

直接输入：B02/2。输出：1086 × 1448 RGBA，1,071,284 bytes，SHA-256 `f4432ccc101e3ff4c3c56354be1563e134f8a5946fbd63cd335a5c5e8cec664c`。

```text
Make a minimal LOCAL EDIT of this Qiguang B02 sprite: lift the SAME closed book and BOTH hands upward together, from the low receiving position to waist level, to make B04.

Translate the entire existing closed book upward by about 75 pixels WITHOUT changing its width, height, thickness, tilt, perspective, cover design or horizontal position. Do not redraw it as a larger book. Keep the viewer-LEFT hand wrapped around its left gold spine and the viewer-RIGHT hand supporting its lower-right corner. Move those same hands upward with the book and bend the elbows naturally to connect them to the stationary shoulders. Do NOT change the grip into a hand resting on top. The small book now partly covers the belt, while the chest star remains visible.

Preserve EVERYTHING ELSE from this exact input sprite: head, face, E02 eyes, mouth, hair, gold star/tag, original costume and belt outside book occlusion, chest pendant, legs, thigh strap, boots, body proportions and locations. Only raise the closed book and its two hands.

Keep the EXACT input 1086 x 1448 full canvas, original blank margins and true alpha transparency. No zoom, crop, resize, recenter, shift of character, background, shadow, extra props, text or labels.
```

## B05/1 / selected

直接输入：B01/1。输出：1086 × 1448 RGBA，1,113,636 bytes，SHA-256 `6e9ffa449b80e6059d12d17d01396496e261668a476d3f4be6e091f6c9629a34`。

```text
Make a minimal LOCAL EDIT of this Qiguang empty-handed preparation sprite to produce B05, just AFTER releasing the book.

Change only the forearms, wrists and hands. Uncurl both hands, open the fingers softly, move the hands somewhat farther apart and slightly lower, with palms angled diagonally down and outward as the wrists withdraw after letting go. This is a quiet release gesture halfway back to the arms-down neutral stance. It must visibly differ from the input's inward-curled receiving palms. Keep the hands empty, not clasped, no thumbs-up and no waving. Keep sleeves naturally attached.

Everything else is unchanged: the same head/face and E02 forward gaze, hair and star/tag, chest star/long pendant, exact original multi-part belt and four gold buttons, shorts, coat, legs, thigh strap, boots, body size and positions. Preserve the original 1086 x 1448 full transparent RGBA canvas, all margins and camera. Do not crop, resize, recenter or shift the character. No book, no new prop, no background, shadow, text or symbols.
```

## B04/4 / retained-intermediate

直接输入：B04/3、P00。输出：1086 × 1448 RGBA，1,072,730 bytes，SHA-256 `198aeb137f249f1ef2ce3b7e500da388ca12bb2b492555909bac1479d9477541`。

```text
Correct ONLY the mistakenly changed LOWER CLOTHING in image 1. Image 1 is the target closed-book-at-waist sprite, and image 2 is the approved P00 costume reference.

Keep the entire closed book, both hands, arms, head, face, hair, boots and their exact locations and sizes in image 1 UNCHANGED.
Restore the clothing directly BELOW and around the book to match image 2: navy BLUE SHORTS with their two separate leg openings, the original parted white coat hem with gold lines at either side, and the original dark detailed belt at its correct waist height BEHIND the book. Remove the incorrect extra visible belt/buckle below the book and the false white central skirt panel that currently covers the shorts. There is no skirt. Original dark shorts should be visible between the lower edge of the book and the bare thighs. Preserve the thigh strap on viewer LEFT and all remaining costume details.

This is a local costume repair of image 1, not a new pose. Keep the exact 1086 x 1448 full transparent canvas, all framing and alpha. No crop, zoom, resize, recenter, background or additional object. Do not alter the book scale or grip while fixing the clothing.
```

## B02/5 / not-selected-size

直接输入：B02/2。输出：1086 × 1448 RGBA，1,073,396 bytes，SHA-256 `55b522a08e0634619bdd29cb16496072a539f21243d73ab94d6abf13229fa329`。

```text
Edit only the closed book in this existing sprite. Make the book visibly a little BIGGER, about one sixth wider and one tenth taller. Keep its upper-left spine corner in the same place, expand it to the right and downward, and adjust the touching fingertips to support the larger right/bottom edges. The intended correction MUST be visible when comparing the book to the input. Keep the same upright angle, navy blank cover, thin gold border and spine, ivory pages and thickness.

Do not change the character, pose, costume, original belt, pendant, face, hair, stars, legs, boots, canvas or overall image scale. The book and contact fingertips are the only edited area. This is an existing 1086 x 1448 transparent full-body sprite. Preserve that exact canvas and all original placement and blank margins. No crop, recentering, resizing of the character, background, new objects, writing or effects.
```

## B02/6 / not-selected-size

直接输入：B02/5。输出：1086 × 1448 RGBA，1,098,447 bytes，SHA-256 `140cf55029fb7517682691cbe4466b979b2396c0702487c95fbc0e805b3ef309`。

```text
Make a tiny precise LOCAL EDIT of this existing sprite. The CLOSED BOOK is now a little too large. Reduce only the book's width AND height by ONE EIGHTH, keeping its center, upright angle, cover design, gold spine and page-block thickness visually the same. It should be a small single-cover volume again, not a broad oversized book. Move only the immediately touching fingertips inward to fit the reduced book edges. Keep the same low carrying pose.

Everything outside the book and contact fingers stays unchanged: full original detailed costume and belt, long pendant, head and E02 eyes, hair, gold star/tag, sleeves/arms, shorts, thighs/strap, boots, scale, position, blank margins and camera. Preserve the exact 1086 x 1448 full transparent RGBA canvas. No recentering, cropping, resizing of the character, background, text or other changes.
```

## B04/5 / selected

直接输入：B04/4。输出：1086 × 1448 RGBA，1,085,872 bytes，SHA-256 `2f32c3e0e62577f1391e82cf3cfffe525db8cc0b80c8b71005d4f3fa51f93743`。

```text
Make ONE local correction to this sprite: REMOVE the extra low black belt with a gold buckle that is visible directly BELOW the book across her hips. That low belt is a drawing mistake. Replace only that mistaken belt region with the matching plain navy blue shorts fabric. Keep the two shorts legs, center seam and pale-blue leg cuffs. Do not add any new belt, buckle, buttons, skirt or decoration below the book. The character's real waist belt is higher up, hidden BEHIND the book; leave that area covered. Remove the small new zigzag gold hip trim with the mistaken low belt.

Do not change the closed book or either hand at all. Keep its existing small single-cover size, position, navy/gold design, grip and supporting palm exactly as shown. Keep the arms, head, face, hair, cape, coat tails, chest pendant, thigh strap and both boots unchanged. Only remove the wrong low belt/hip trim.

Preserve the exact original 1086 x 1448 full transparent RGBA canvas and all framing. No crop, zoom, shift, resize, recenter, background, text or additional object.
```

