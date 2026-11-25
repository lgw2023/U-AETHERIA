# 栖光 C03 八表情实际生成提示词

**日期：** 2026-11-25 · **阶段：** [Issue #69](https://github.com/lgw2023/U-AETHERIA/issues/69) · **工具：** 内置 imagegen 编辑，`transparent_background=true`。

八次调用均只引用同一 C03 原件（SHA-256 `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`），不串接其他表情。E02 未调用生成，按字节保留。下列公共段与每次追加段直接拼接，即为该次完整实际 prompt；追加段前只有一个换行。独立交付包同时保存每次完整原文。

## 1. 公共段（逐次原样使用）

```text
Use case: identity-preserve / precise facial expression edit.
Asset type: production full-body transparent PNG expression for the U-AETHERIA Qiguang desktop companion.
Input image 1 is the approved C03 E02 master and the ONLY edit target. Make a localized facial expression edit of this exact artwork. Preserve its actual 1086 x 1448 portrait 3:4 canvas, complete full-body composition, fixed head size/position, short ink-blue bob and pale curled tips, ahoge, gold star and hanging tag on viewer RIGHT, thigh strap on viewer LEFT, cape-like moon-white coat, navy trim, gold embroidery, blue shorts, belt, relaxed empty hands, legs, and both dark boots. Match ALL original lines, colors, shading, lighting and transparency outside the facial edit. Do not redraw, re-pose, reframe, zoom, recenter, mirror, lengthen hair, add props, add shadow or background.
Facial work only inside the skin/eyes/brows/mouth of the existing face, roughly x=317..796 y=480..800; protect hair bangs even within that region. Preserve round cheeks, tiny chin, face contour, iris design purple upper half to amber-gold lower half and original eye positions. Neutral standing body stays completely unchanged. Low-intensity expression legible at 186 x 248 pixels.
Deliver one full-body image, real transparent alpha background and same transparent margins. No labels, symbols, tears, text, watermark, border, extra character, contact sheet or inset.
```

## 2. 七种表情的首轮追加段

### E01 · attempt 01

```text
Expression to create: E01 自然微笑. Change ONLY the neutral mouth to a small gentle CLOSED-mouth smile with subtly lifted corners; gently lift the lower eyelids a little, keeping both eyes OPEN and the original everyday eye aperture, relaxed brows and steady forward gaze. This is a soft welcoming smile, not laughter. Keep the nose, blush level and face silhouette unchanged.
```

### E03 · attempt 01

```text
Expression to create: E03 惊讶 / gentle surprise. Only adjust the brows a little upward, lift the upper eyelids to make the eyes modestly wider, and turn the neutral closed mouth into a small clearly open oval mouth. Keep both irises the original size, upper purple/lower amber gold, with calm dry highlights and forward gaze. Preserve round cheeks, tiny chin, and the exact face and head silhouette. No teardrops or watery sad eyes. The mouth is small with a warm dark inner tone and restrained lower inner highlight, not a large black hole. Body, hands, head position and everything outside facial features stay exactly as in the source.
```

### E04 · attempt 01

```text
Expression to create: E04 害羞 / a shy, reserved gentle expression. Only soften the eyebrows, shift both pupils very slightly toward viewer LEFT and a little downward inside the original unchanged eye positions, lower the upper eyelids just a little, draw a very small restrained CLOSED-mouth smile with tucked-in corners, and add a soft faint warm blush on both cheeks. This should read as shy through gaze and mouth, not just blushing with a big smile. Eyes remain clearly open; maintain the upper-purple/lower-amber iris gradient. Do not tilt or lower the head itself. Preserve exactly the original face contour/chin, hair, costume, hands, stance and foot positions.
```

### E05 · attempt 01

```text
Expression to create: E05 鼓腮 / gentle puffed cheeks, a playful closed-mouth pout. Keep eyebrows relaxed and eyes almost exactly the master neutral open eyes, without anger. Show small air-filled bulges in both lower cheeks using delicate short curved cheek tension lines and subtle shading, and a small tightly closed pursed mouth at the original mouth center. Slight local cheek fullness is permitted but the head scale, chin point, jaw placement and overall facial silhouette should stay as close as possible to C03. This is visibly puffing air in the cheeks, not a neutral straight mouth, not sadness, not a smirk. No frown, no angry brows, no blush symbols. Keep all hair, accessories, costume, hands, legs and boots completely unchanged.
```

### E06 · attempt 01

```text
Expression to create: E06 闭眼轻笑. Change ONLY the facial expression to a gentle eyes-CLOSED smile. Both eyes close into natural upward smiling arcs in exactly the existing eye positions; brows relaxed. A small softly open smiling mouth, modest width, with a restrained warm inner mouth/tongue tone; no teeth emphasis and no large black hole. Slightly lifted cheeks but keep original face outline and head absolutely fixed. Calm light laughter, not an exaggerated shout. No additional blush symbols or tears.
```

### E07 · attempt 01

```text
Expression to create: E07 认真 / attentive focused concentration. Change only facial features: draw the eyebrows slightly closer to the center and subtly lower their inner ends, with a mild thoughtful angle rather than an angry V; gently lower the upper eyelids for a steady clearly focused forward gaze, keeping the original eye size and purple-to-gold irises visible. Set a small firm closed mouth with almost straight, composed corners. Warm and quietly serious, ready to listen carefully. Must be perceptibly more concentrated than E02 calm, yet not angry, scowling, glaring, biting lips, gritting teeth or hostile. Keep face contour, head pose and all body/costume details unchanged; no hand gesture or prop.
```

### E08 · attempt 01

```text
Expression to create: E08 委屈 / gently downcast, feeling a little hurt. Change only the brows/eyelids/mouth: subtly lift the inner ends of the eyebrows into soft worried arcs, lower the upper eyelids a little, keep the same clearly visible purple-to-gold irises and original pupil size, and make a small CLOSED mouth with gently lowered corners, a shallow downturned curve. Expression restrained and tender, distinguishable from E03 surprise through closed mouth and lowered eyelids. No crying tears, tear streaks, wet oversized highlights, trembling effects, blush lines, or sadness symbols. Keep face and chin shape, head position, full body stance, hands, clothing, accessories and all transparent margins exactly as in C03.
```

## 3. E07 attempt 02 · 选用修订

首稿眉形成明显 V 势，整体偏严厉/不悦。第二次仍从 C03 原件编辑，保持低强度认真，主要依靠略收眼睑与小平口区分；首稿与实际提示词在交付包 `iterations/`、`prompts/` 保留。

```text
Expression to create: E07 认真 / quiet, attentive concentration, very low intensity. Retain C03's SOFT NEARLY HORIZONTAL EYEBROWS: do NOT make any V shape, angry diagonal, scowl or dramatic inward brow dip. The brow inner ends should stay almost at the same height as their outer halves, with at most a tiny lowering of 5 source pixels, keeping a smooth gentle arc. Convey focused attention mainly through a slightly lowered upper eyelid (about 10–15% smaller vertical eye aperture than C03) and a very small composed CLOSED almost horizontal mouth. The eyes look directly forward with clear purple upper / amber lower irises; keep normal pupil size and highlights. Expression says 'I am listening carefully and thinking', not displeasure or anger. Preserve the master face outline, eye centers, chin, hair and every part of the body exactly. One full-body transparent image with identical 1086x1448 framing.
```

## 4. 实际输出与选择

所有选用单张均为 1086 × 1448 RGBA。E01/E03/E04/E05/E06/E08 使用首次输出，E07 使用第二次输出；文件摘要与实际目视结果归[本轮审阅](../../quality/qiguang-expressions-c03-r01-2026-11-25.md)及[机器记录](../../quality/qiguang-expressions-c03-r01-2026-11-25.json)。输入与输出均未裁紧或逐张重新居中。生成成功本身不代表美术通过。
