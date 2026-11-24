# 栖光 v0.2：生成输入与修改链

**日期：** 2026-11-24 · **用途：** 栖光概念图历史生成记录与女性返修输入，关联 ART-W02 / ART-W05。\n\n**定位更正：** v0.2 生成输入曾将栖光描述为中性角色；该设定已被产品决定撤销。历史提示词保留以追溯已生成图稿，不能继续作为有效制作 brief。当前有效性别设定以[栖光女性角色 brief](../official-character.md)为准。

本次由 OpenAI imagegen 按[角色 brief](../official-character.md)生成新图，再以上一步输出为参考修订。前一轮《栖光：星夜陪伴角色设计板》只取得附件记录，原图未载入本次制作；因此本轮不声称已完成与该原图的视觉一致性对照。

## 1. 生成设置与输出关系

所有调用均设置 `transparent_background: true`。首张使用纯文字输入，后续每次只引用表中指定的上一张图。未用脚本裁切、重绘、补透明通道或改变图像字节；PNG 检查只读取尺寸、alpha 与摘要。

| 步骤 | 输入 | 输出角色 | 本轮处理 |
|---|---|---|---|
| 01 | 本页完整文字 brief | 中性初稿 A | 保留过程记录；纸片发饰与过长披肩进入修订 |
| 02 | 初稿 A + 修订指令 | QG-02-neutral | 本轮中性候选；墨蓝折页发束、短披肩 |
| 03 | QG-02-neutral + 八表情指令 | 表情板 A | 八种语义首次排版；头顶留白不足 |
| 04 | 表情板 A + 构图指令 | QG-02-expressions | 本轮八表情候选；补头顶留白，脚底仍需精修 |

输出摘要、实际尺寸、目视观察及后续修订见[样张记录](../qiguang-review-v0.2.md)。文字中的目标尺寸、比例、位置是创作要求；实际结果以测量和图面为准。

## 2. 完整创作输入

### 01 · 中性 Q 版初稿

```text
Create the next production-review concept for U-AETHERIA's original companion candidate 栖光 (Qiguang), using the established written character specification below; this is a new illustration, without an image reference. Deliver ONE clean, full-body, front-facing chibi character on a truly transparent background, portrait 3:4 canvas. This is an original character illustration, not a UI screenshot or design board.

Preserve and refine the recognizable identity into a quiet, capable little traveler / archivist: ink-navy short hair (#27364B) with one clearly readable folded-page-shaped hair tuft on the CHARACTER'S LEFT; a mist-teal (#D9E9E5) two-layer short cape with the CHARACTER'S LEFT side slightly longer; a warm ivory (#F4EEDF) simple tunic; charcoal blue-gray (#546A79) short boots; exactly one warm amber (#E7B86C) vertical bookmark-shaped clasp centered on the chest. Warm natural light skin, amber-brown eyes, no silver hair. The three important recognition points are the folded-page tuft, asymmetrical two-layer cape, and amber vertical clasp. A small plain folding notebook can be stowed at the belt, with no extra ornaments.

Proportions: about 2.75 heads tall, a large expressive but not infant-like head, compact torso, distinct arms and short legs, clear separate boots. Friendly gender-neutral design. Calm natural small closed-mouth smile, relaxed arms down, relaxed balanced standing pose, feet at the same baseline. Clear dark navy outline, restrained soft cel shading, clean broad color shapes, minimal tiny details; should remain recognizable when the entire image is shown at 186 by 248 CSS pixels. Polished hand-drawn anime game character concept, warm and serene, not a plastic toy.

Framing: complete hair tuft and both feet inside the image, no cropped body parts. Aim for head top about 6% down from canvas top, feet baseline about 92% down, body horizontally centered. Keep generous transparent side margins and no detached props or floating sparkles. Strictly transparent background: no white panel, no checkerboard drawn into image, no floor, no shadow beneath feet, no scenery, no text, no labels, no logo, no watermark, no grid, no extra character views. Keep all body details coherent and uncluttered.
```

### 02 · 识别点与短披肩修订

```text
Refine this exact original Qiguang chibi character illustration for U-AETHERIA. Retain the face, ink-navy hair color, amber-brown eyes, ivory tunic, chest bookmark clasp, simple boots, notebook at belt, quiet friendly expression, clean line art, soft cel shading, and the same character identity.

Make only these deliberate design corrections:
1. The cream paper-shaped ornament on the CHARACTER'S LEFT side of the hair (viewer right) must become an INTEGRAL INK-NAVY HAIR TUFT shaped like a folded page, not a cream clip, hat, or paper accessory. It should read as one angular folded lock of the same hair, with a subtle blue-gray plane for the fold. Remove the separate giant upward central ahoge so there is only the folded-page side tuft as the signature.
2. Shorten the mist-teal double-layer cape into a genuinely SHORT shoulder cape. The CHARACTER'S LEFT edge (viewer right) is slightly longer, but its longest corner ends near the hip / upper thigh, clearly above the knees. Two broad overlapping cape layers, clean silhouette. No long tail behind the lower legs.
3. Make the silhouette a little more compact, about 2.7–2.8 heads tall, with shorter legs and clearly separated boots. Keep the body balanced rather than baby-like.
4. Ensure a pristine transparent cutout: no detached colored flecks, no opaque/near-transparent isolated debris, no ground shadow, no background. Include the complete character with generous margins, on a portrait 3:4 canvas. Top of hair near y=0.06 and the bottoms of both boots near y=0.92. Center the character and keep both boots on one baseline.

Exactly one complete neutral standing character. No added text, labels, grid, logo, props, second pose, scenery, or other changes.
```

### 03 · 八表情板

```text
Create an eight-expression FULL-BODY review sheet for this exact original U-AETHERIA character, Qiguang. Use the supplied character image as the visual model: preserve its same ink-navy short hair, folded-page-shaped navy hair lock on the CHARACTER'S LEFT / viewer right, mist-teal double-layer short cape longer on character left, ivory tunic, amber vertical chest bookmark clasp, notebook at belt on character left, skin tone and blue-gray boots. Retain the refined short cape ending at upper thigh, never add a long trailing cape or cream hair clip.

Output a clean TRANSPARENT PNG sprite concept sheet in a precisely regular 4-column by 2-row layout. The whole canvas is LANDSCAPE 3:2. Each of its eight equal rectangular cells is PORTRAIT 3:4. Exactly one entire character per cell, all front-facing in the same relaxed arms-down neutral standing pose, identical body proportions and scale (about 2.75 heads), clothing, hair silhouette, lighting, outline thickness, and colors. Complete hair and feet inside every cell, separated transparent margins. Center every character on its own cell x=0.5, with head top near cell y=0.06 and both boot soles on cell y=0.92. Space columns and rows evenly. There must be exactly eight full characters, no extra faces or body parts. No panels, gridlines, borders, backdrop, labels, text, scenery, floor shadows, floating symbols or detached props.

Change ONLY the eyebrows, eyes, cheeks and mouth to produce these expressions in this EXACT reading order, left-to-right then top-to-bottom:
TOP ROW
1. Natural smile: open relaxed eyes, a small warm closed-mouth upward smile.
2. Calm neutral: open relaxed eyes, neutral horizontal small mouth, relaxed eyebrows, visibly distinct from the smiling first face.
3. Surprise: wider eyes, clearly lifted brows and a small open O-shaped mouth.
4. Shy: cheeks softly flushed, eyes glancing slightly down to the side, shy tiny closed smile.
BOTTOM ROW
5. Pout: puffed round cheeks, visibly compressed tiny pout mouth, mildly scrunched brows, not rage.
6. Closed-eye soft laugh: BOTH eyes closed with clearly drawn upward crescent lines, smiling mouth slightly open, happy cheeks.
7. Serious / focused: level forward gaze with gently lowered focused eyebrows, small straight closed mouth, alert but not angry.
8. Sad / aggrieved: inner eyebrows lifted, slightly glossy downcast eyes and a tiny downward-curved mouth, no dramatic crying stream.

Faces must read clearly at small size without relying on labels. Keep the exact same face shape and no head tilting or body movement between expressions. Clean polished anime chibi illustration, broad shapes, restrained cel shading. Transparent means actual alpha channel, not a drawn checkerboard or solid black/white panel.
```

### 04 · 表情板构图修订

```text
Revise ONLY framing and transparent edge cleanliness of this exact eight-expression Qiguang sheet. Preserve all eight characters, faces, expressions, colors, clothing, identity details, and the 4 columns by 2 rows order. Do not redesign or repaint expressions.

Keep the landscape 3:2 canvas and precisely equal 4 x 2 grid. Each cell is portrait 3:4. Currently heads sit too close to the top of each cell. Reduce each full character uniformly to about 94% of its present size, and center it at 50% of its own cell width. Position it so its topmost hair is at 6% of cell height and boot soles at 92% of cell height. Give all eight cells the same positioning, same scale, and shared baselines. Nothing may touch or extend beyond the 4% safe margin around each cell. All hair and boots remain fully visible. No visual gridlines or labels.

Remove the entire blurred dark backdrop and any halos or stray flecks so there is absolutely nothing surrounding the characters: actual alpha transparency and clean antialiased cutout edges. Do not draw black, gray, white, or checkerboard in the background. Preserve solid opaque interior character colors. No added ground shadows, outlines around a panel, text, or extra elements. Eight identical-layout full-body characters, changing facial expression only, on pristine transparency.
```

## 3. v0.3 女性角色返修输入（当前有效）\n\n以下提示词取代 v0.2 中性设定。以现有识别点为延续基础，但必须输出明确的成年女性角色设计（不幼态、不性化），保持原有画风、配色与构图质量。\n\n```text\nRedesign U-AETHERIA's original companion character Qiguang as a clearly female young adult woman. This is NOT a gender-neutral character and must not read as androgynous. Preserve the established identity: short ink-navy hair, the folded-page-shaped hair tuft on her character-left side, the asymmetrical two-layer mist-teal short cape, warm ivory outfit, one vertical amber bookmark clasp on the chest, and a small folding notebook at her waist.\n\nCreate a polished full-body chibi character, front-facing, about 2.75 heads tall, on a truly transparent portrait 3:4 canvas. Give her a recognizably feminine but natural face: softer cheek and jaw contour, expressive feminine eyes, delicate brows, subtle nose and mouth, a gentle confident expression. Use a feminine silhouette and garment tailoring through proportion, neckline, waist shaping and fabric folds; keep it tasteful, practical, modest, and suitable for an all-ages desktop companion. Do not add exaggerated breasts, sexualized posing, revealing clothing, childish proportions, or generic princess styling.\n\nKeep the three signature features highly legible at 186 x 248 CSS pixels: folded-page hair tuft, layered short cape, amber bookmark clasp. Keep the original palette: ink navy #27364B, mist teal #D9E9E5, warm ivory #F4EEDF, amber #E7B86C, blue-gray #546A79. Her character-left cape side remains slightly longer. The notebook stays stowed at her character-left waist.\n\nComplete hair and both feet inside the frame, feet on one baseline, centered with generous transparent margins. No text, labels, logo, watermark, background, checkerboard, floor, detached ornaments, extra characters, or multiple views. Actual alpha transparency, clean antialiased edges.\n```\n\n八表情板必须引用这张新的女性母版，严格保持同一女性脸型、眼型、发束和服装；八格只改变眉眼口与轻微面部状态，不得回到中性/性别模糊设定。\n\n## 4. 继续制作时沿用的约束

后续修图仍以角色自身左右描述：折页发束、略长披肩和收纳簿都在角色左侧，即正面图的观者右侧。八表情排序保持“自然微笑、平静、惊讶、害羞、鼓腮、闭眼轻笑、认真、委屈”，便于现有本地预览器按 4 × 2 格读取。

下一次优先统一单图与表情板的角色尺度及脚底位置、区分平静与认真、核对透明边缘，然后补正侧背和分层。生成图不是分层源稿、绑定模型或完成的动画片段；生产交接仍沿用[Live2D 制作交接](../live2d-production.md)。

