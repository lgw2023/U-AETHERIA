# 栖光 C03 正侧背 R01：实际生成提示词

日期：2026-11-26 · Issue [#73](https://github.com/lgw2023/U-AETHERIA/issues/73)

本轮使用内置 imagegen，`transparent_background=true`。以下为六次调用的完整实际 prompt；输入角色与选用状态逐项登记。生成原件保留在仓库外，不经过补画或去色。正面 C03 未重新生成；E02 半身为固定视窗的像素导出，没有调用生成模型重画脸。

主线起点为 `812587f61b607251bb82bf61053dffee4e28cf92`。正式参考上传副本与 Release 原件字节不同，沿用[原输入登记](../qiguang-reference-assets.json)，不混写摘要。

## 1. S01 · 首个侧视草稿

- 输入：C03 + REF-01 上传副本。
- 输出文件：`qiguang-c03-left-profile-s01.png`。
- 选用结论：头脸/肩腰偏高，腿段偏长；保留为历史草稿。

```text
Use case: identity-preserve.
Asset type: U-AETHERIA Qiguang C03 production turnaround, single LEFT PROFILE standing full-body sprite, transparent background.
Input 1 is the APPROVED C03 E02 master: preserve its exact character identity, roughly two-head chibi proportions, ink navy bob with muted periwinkle tips, rendering style, stroke weight, muted moon-white/navy/gold palette, costume construction, head-to-body scale and neutral E02 expression.
Input 2 is the official REF-01 specification poster: use ONLY the short-haired standing side view and garment construction as supporting geometry; do not adopt its taller human proportions or other poses.
Primary request: Rotate C03 into a strict 90-degree profile facing the LEFT edge of the image. Her anatomical LEFT side is toward the viewer. One visible purple-over-gold eye in neutral open E02 shape, tiny closed level mouth, small round cheek and chin. No three-quarter face, no second eye, no gaze toward camera.
The gold five-point star with navy bow, amber ribbon and hanging rectangular cream/gold tag belongs to HER LEFT temple, so it is clearly on the NEAR visible side. The dark thigh strap belongs to HER RIGHT thigh, the FAR leg; hide it naturally behind the near unstrapped left leg rather than moving it onto the near leg.
Keep the short neck-length bob, curved ahoge and pale tips, moon-white shoulder/cowl fold, navy shoulder band, narrow gold edges, the flared white sleeve with navy cuff, gold sleeve motifs, blue shorts, and dark short boots. Side shows layered sleeve and coat-tail, no skirt. Arms at rest at sides; standing feet not walking. Both boot toes point LEFT, heels RIGHT; modest visible far boot overlap, feet on a single horizontal floor. Do not add props or redesign ornaments.
Canvas and scale: portrait 1086 x 1448 RGBA requested, matching input 1 framing. Main head crown around y=198, ahoge top around y=83, lower chin around y=793, boot soles around y=1322, horizontal standing axis centered around x=554. Body height, head diameter and foot baseline must stay equal to C03. A profile is naturally narrower: leave more empty transparent space to left/right, do NOT enlarge to fill width or crop the hair. Keep all hair, hanging tag, coat tails and complete boots in frame.
Style: exact polished 2D anime chibi linework and soft cel shading of C03, gentle front ambient light, no dramatic rim light, no noisy texture.
Background: genuinely transparent alpha, no checkerboard painted into image, no ground plane, no drop shadow, no text, labels, logo, border or extra views.
Only output the one clean left-profile sprite.
```

## 2. S02 · 侧视比例修订草稿

- 输入：S01 + C03。
- 输出文件：`qiguang-c03-left-profile-s02.png`。
- 选用结论：修订过量且变为 1055 × 1491；未选用。

```text
Use case: identity-preserve, precise proportion correction.
Input 1 is the LEFT-PROFILE candidate to EDIT. Input 2 is the APPROVED C03 front master used solely for matching vertical proportions and scale. Output remains the same pure left-facing profile as input 1, never change to front view.
Make one targeted correction: input 1's head/chin, shoulders and waist are too high and its bare leg segment too long compared with C03. Fix the vertical proportions while preserving the approved-looking side construction, star/tag position on the near anatomical LEFT side, only one visible neutral purple/gold eye, short bob colors, outfit, clean line art and transparent background.
Exact intended full-canvas landmarks on a 1086 x 1448 canvas:
- Keep main head crown near y=198 and ahoge top near y=83; do NOT translate the whole figure.
- Enlarge the head downward: move the chin from about y=735 to about y=793, and eye center from about y=586 to about y=625. Keep its round cheek and small nose in strict profile. The side bob's lower curls should reach around y=830 rather than y=770.
- Move the collar/shoulder and waist down together: shoulder around y=830-890, belt center around y=970 rather than y=915.
- Shorten the exposed thigh/leg segment so this remains C03's two-head chibi body, not a taller fashion figure.
- Both boot soles land on y=1322, not y=1306; boot shafts begin near y=1198. Toes point left and heels right, stationary two feet naturally overlapped.
Preserve the horizontal axis, near-side gold star/navy bow/amber ribbon/tag, far-side-only right thigh strap, all clothing color blocks and thin gold trim, sleeve and coattail layers. No added accessories, no redrawing the design, no new gesture, no extra eye, no three-quarter view.
Entire sprite fits with the same transparent 1086 x 1448 canvas margins. Transparent alpha; no text, border, background or ground shadow.
```

## 3. S03 · 侧视局部比例修订草稿

- 输入：S01。
- 输出文件：`qiguang-c03-left-profile-s03.png`。
- 选用结论：仍为 1055 × 1491，头脸与站立位置未满足本轮构图；未选用。

```text
Edit this exact left-profile sprite. Keep the same 1086 x 1448 canvas, transparent background, and same pure side view facing LEFT. Preserve the design, rendering style, colors, horizontal placement and width.

Make ONLY a modest vertical proportion adjustment:
The crown of the main head stays exactly where it is, near y=200. Make the HEAD approximately 10 percent taller downward, without widening it. This moves the eye center from about y=586 to y=625 and the chin from about y=735 to y=793. Extend the lower bob curls accordingly to just below the new chin. Do not move the top of the head or ahoge downward; do not zoom in.
Compress the short BODY below that new chin by about 8 percent vertically. Collar and shoulder should begin just below the new chin, belt near y=970, shorts/upper thighs near y=1100, boot shafts near y=1200, soles on y=1322. This makes a round-headed, SHORT-BODIED two-head chibi, keeping the bottom of both boots at nearly the same original height, just 14 pixels lower. The exposed thighs are SHORTER, not longer.

Keep the gold star with bow and hanging tag on the near-side left temple, only one visible neutral purple-over-gold eye, tiny closed mouth, white cowl, navy/gold shoulder trim, white sleeve, blue shorts, side coat tail and dark short boots. Near left thigh has no strap; far right leg remains mostly hidden. Keep the feet at rest, toes pointing left and heels right.
Do not change pose, add objects, change canvas aspect ratio, shift the entire drawing, make the head wider, or introduce a three-quarter view.
Only output the corrected single sprite on genuine transparent alpha.
```

## 4. S04 · 本轮选用侧视候选

- 输入：C03。
- 输出文件：`qiguang-c03-r01-left-profile-e02.png`。
- 选用结论：从 C03 直接转侧视，恢复 1086 × 1448，眼线/腰线/脚底更贴近基准；送本机网页复核。

```text
Use case: identity-preserve. Turn this APPROVED C03 character exactly 90 degrees in place into a LEFT-FACING PROFILE. Produce a matching model-sheet side view, not a new design.

Use ONLY this image as the authoritative design and scale. Preserve the original 3:4 portrait framing and transparent 1086-by-1448 canvas. Keep the same large head, very short body and short legs. Keep the TOP OF SKULL, BOTTOM OF CHIN, SHOULDER LINE, WAIST LINE and SOLES on the same horizontal levels as in the input: the side-view chin must be level with the input chin, the side-view eye center level with the input eyes, and both boot soles level with the input soles. Do not enlarge the sprite to fill the narrower side silhouette. Do not crop or stretch the canvas.

She faces the left image edge in strict profile: one visible eye, a tiny side nose and closed neutral mouth, no far eye. Purple upper / gold lower iris and soft relaxed eyelid matching E02. The visible side is her anatomical LEFT: the gold star with navy bow, gold ribbon and cream rectangular hanging tag is visible above the near ear. Her right-thigh strap is on the FAR leg and is naturally hidden. Keep the short ink-blue bob with muted pale-blue tips and curved ahoge, white folded cowl, navy-and-gold shoulder band, white wide sleeve, navy cuff, blue shorts, layered white/navy coat tails and dark gold-trim ankle boots. Standing, arms relaxed at sides. Boot toes point left, heels right, slightly overlapping far boot, no walking gesture.

The lower face, neck and body should remain at the SAME HEIGHTS as the front master. Identical clean 2D anime chibi rendering, color palette and small silhouette details. Transparent alpha, no floor shadow, no labels, no text, no extra view or object.
```

## 5. B01 · 首个背视草稿

- 输入：C03 + REF-01 上传副本。
- 输出文件：`qiguang-c03-back-b01.png`。
- 选用结论：背中菱形过大，脚底低约 22 源像素；保留为历史草稿。

```text
Use case: identity-preserve.
Asset type: U-AETHERIA Qiguang C03 turnaround, one pure BACK standing full-body sprite, transparent.
Input 1 is the approved C03 E02 master: use its exact roughly TWO-HEAD chibi proportions, short bob silhouette, head size, coat sleeves and tails, boots, rendering style and moon-white/navy/gold colors. Input 2 is official REF-01: use only the short-haired rear standing view at the top for the back construction. Do not use its taller human figure proportions.
Turn the C03 figure exactly 180 degrees away from the viewer, a straight orthographic rear view, upright at rest with both feet on the same horizontal plane. No face or eyes visible. No three-quarter rotation. Keep both side edges balanced while respecting asymmetric accessories.
Head: large short INK-NAVY neck-length bob with lavender/periwinkle blue tips, soft inward and outward curls like C03. Keep the single curved ahoge. Do NOT grow the hair to the waist. The gold star accessory is on HER ANATOMICAL LEFT, therefore it belongs at the LEFT hair edge in this rear image. Only the naturally visible outer star/ribbon edge may appear, with most star/tag hidden by the head. Do not mirror it to the right or paste the whole front-facing ornament onto the rear crown.
Rear clothing based on REF-01: short hair leaves a MOON-WHITE COWL/HOOD FOLD exposed across the shoulders. A navy shoulder border forms a downward V over the white upper back, with narrow gold trim. White cape-like jacket back widening toward its hem, navy side panels/lining, small gold details. At the lower center back hem retain the reference's single small blue diamond inset with a fine gold diamond frame. Sleeves white with navy cuffs/gold edging; arms resting beside body and small hands naturally visible. Blue shorts partially visible below the jacket, bare thighs, dark ankle boots. HER RIGHT thigh strap is on viewer RIGHT in this rear view, and may be partly occluded by coat. Never copy the front chest star pendant or front belt buckle onto her back.
Boots seen from behind: simple dark rear shafts, small heels and thin golden sole trim, no front gold star badges pasted onto the back.
Composition must MATCH C03's same source-canvas scale: portrait 1086 x 1448 RGBA requested; curved ahoge top near y=83; main head crown near y=198; lower head/bob around y=800; shoulders/hood around y=810-900; boot soles horizontal near y=1322. Same overall standing height and head/body proportions, body axis near x=554. Preserve comfortable transparent margins and entire hair, coat tails, hands and both boots.
Rendering: polished clean 2D anime chibi, identical stroke weight and soft cel shading to C03, subdued purple-blue hair, warm moon-white coat, restrained amber gold accents.
Background fully transparent alpha. No floor, shadow, text, labels, border, contact-sheet layout, extra views or objects. Output only one rear full-body sprite.
```

## 6. B02 · 本轮选用背视候选

- 输入：B01。
- 输出文件：`qiguang-c03-r01-back.png`。
- 选用结论：缩小蓝色菱形并调整腿部高度；送本机网页复核。

```text
Use case: precise-object-edit / identity-preserve.
Edit this exact rear-view sprite, keeping the SAME 1086 x 1448 portrait canvas, same camera, same framing, same head and entire upper body pixels/design as closely as possible.
Only two small corrections:
1. Make the blue-and-gold diamond on the LOWER CENTER COAT HEM half its current width and height. It should be a small restrained blue inset in a thin gold diamond border, about 50 pixels wide, not the current large badge. Keep it at the same lower center hem position. Keep the rest of the white coat, navy V shoulder band, white folded cowl and all gold trim unchanged.
2. Raise the soles of both rear-facing boots by ONLY 22 pixels, from about y=1344 to y=1322, shortening the exposed legs very slightly to do this. Do not translate the whole character or change the head, hair or shoulder heights. Preserve both complete boots, small heels, gold sole line, and rear orientation.
Everything else remains identical: pure 180-degree back, short ink-blue bob with pale blue tips, ahoge top around y=80, main crown y=198, left-edge star/ribbon partly hidden, right-thigh strap at viewer right, moon-white coat, blue shorts, side tails and small hands. No new decoration, no face, no frontal boot star, no belt buckle on the back.
Keep original transparent alpha background and identical portrait aspect ratio. No text, no shadows, no extra views.
```

## 审阅口径

S04 / B02 的离线原画观察及测量见[阶段报告](../../quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md)。生成成功不代表网页或原生验收完成；背部接缝、小金纹与隐藏结构的转面补绘按推定记录。半身只保留父图已有像素，完整八件仍须从已验收 R01 原件在本机统一导出。
