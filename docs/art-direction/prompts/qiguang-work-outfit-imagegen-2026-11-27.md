# 栖光 C03 书桌工作装 W01 生成追溯

**日期：** 2026-11-27 · **Issue：** [#105](https://github.com/lgw2023/U-AETHERIA/issues/105) · **工具：** 内置 imagegen，透明背景编辑，1 次调用、1 张候选。

## 输入及次序

1. `qiguang-master-c03-e02-raw.png`：编辑目标，已验收 C03 基础装；1,081,243 bytes，SHA-256 `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`。
2. `ref-01-chat-upload.png`：本会话用户附图“栖光女性陪伴角色设计规格海报”的副本；3,269,543 bytes，SHA-256 `17b4b768222bb58663c203e13391038739cd609f0cd652c2dd81e6063825002e`。工作装正面结构主参考。
3. `ref-02-chat-upload.png`：本会话用户附图“栖光角色设定与项目更新板”的副本；3,415,605 bytes，SHA-256 `bd0389b9071c14aeb6370b1afb7d81295fe7b3aaacaac965094840ab17e2eaaf`。辅助核对衣装、配色与身份。

输入 2/3 都为 1536×1024 RGBA。它们是已登记的聊天上传副本，不是 Release 原始字节；正式原件来源关系沿用[输入记录](../../quality/qiguang-reference-intake-2026-11-25.md)。先实看三个输入后进行编辑。

## 实际提示词

```text
Use case: identity-preserve.
Asset type: U-AETHERIA / Qiguang C03 / ART-W04 work outfit / W01 candidate, one transparent full-body E02 sprite.
Input image 1 is the exact edit target: the accepted C03 neutral full-body sprite. Images 2 and 3 are the official character boards; use ONLY their small standing WORK OUTFIT ("工作装") figures as clothing references. The short-haired work outfit in image 2 is primary.

Make a carefully controlled clothing-only edit of image 1. Preserve its exact chibi character identity, rendering style, outline weight, round face, small chin, relaxed neutral E02 eyes and closed short mouth. Preserve the dark ink-blue short bob with pale blue tips, the entire hair silhouette and curved cowlick, the purple-above/gold-below irises, and the gold star/bow/tag on the VIEWER'S RIGHT (character's left). Keep the head, face, hair ornament, feet, and both hands in precisely their original positions and at their original size. Preserve the original boots, dark leg strap on the VIEWER'S LEFT thigh, shorts length, leg lengths and stance. Preserve the same complete 1086 x 1448 portrait canvas, centered placement, top and bottom margins; no auto-cropping, zooming or enlargement.

Replace the original moon-white cape coat, long sleeves and long side tails with the formal-reference work outfit: a moon-white short-sleeve collared shirt with navy cuff bands; a fitted ink-navy short V-front waistcoat with restrained warm-gold edging and small gold buttons; a narrow dark neck detail and one small central gold ornament; a dark brown belt with gold buckle and compact brown/gold side belt tabs or pouches; deep-blue cuffed shorts. Preserve the original C03 blue/gold colors and boots. Remove the cape, shoulder drape and long coat tails completely so the short shirt sleeves and forearms are clearly visible. Short sleeves end above the elbows. Small dark wristbands echo the official work outfit. The empty hands stay in the original C03 relaxed slightly-open lowered pose; do not change the gesture.

The result must look like the exact same accepted C03 sprite changing clothes, not a redesigned character. Keep adult feminine companion styling translated into the established wholesome chibi proportions. Clean readable silhouette at a tiny desktop size; simplify only clothing microdetails when needed. No book, furniture, held prop, extra accessory, scenery, text, labels, sheet layout, watermark or shadow beneath the feet. One full character, with genuinely transparent alpha background. Keep the entire cowlick, star tag, fingertips, legs and both boots fully visible. Output one PNG candidate.
```

## 输出与制作取舍

输出保存为 `qiguang-work-outfit-c03-e02-w01-raw.png`，1086×1448、8-bit RGBA，1,029,511 bytes，SHA-256 `050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb`。工具原始输出逐字节复制为该文件名，未裁切、缩放、重定位或人工改像素；C03 原件保留。

本轮以 REF-01 为主，未采用 REF-02 腿旁较长垂挂片。固定 C03 短发、靴形、腿带和空手姿态是便于同尺度对照的制作取舍。提示词中的“保持”是制作目标，输出存在重绘差异，不能据提示词宣称像素相同。实际 alpha 边界和离线观察见[阶段记录](../../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)。

原图、两张参考副本、精确两格源图表及离线审阅板随仓库外交付包提供。公开仓库只保存元数据、制作说明与审阅结论。
