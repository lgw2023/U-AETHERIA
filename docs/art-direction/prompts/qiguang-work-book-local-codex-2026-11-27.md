# ART-W04 · 栖光工作装持书 WP01 本地 Codex 任务

**日期：** 2026-11-27 · **Issue：** [#109](https://github.com/lgw2023/U-AETHERIA/issues/109)。

**现在执行任务 A：回传一张已验收 P04 原件。** WP01 尚未生成，任务 B 保留给收到新候选之后。当前状态和实际证据见[阶段记录](../../quality/qiguang-work-book-c03-r01-2026-11-27.md)，制作要求见[brief](../qiguang-work-book-production-brief.md)。

## 当前可直接粘贴的简版

```text
请为 U-AETHERIA Issue #109 / ART-W04 工作装持书 WP01 准备原图输入。现在只执行“P04 回传”，不执行尚未生成的 WP01 验收。先读最新 AGENTS.md、CONTRIBUTING.md 和 docs/art-direction/prompts/qiguang-work-book-local-codex-2026-11-27.md；制作基线 main 为 0e459a69de5452f13c2673d3bf44df617a190cb2，保留 W01 #107/#105、A11 及后续成果。

仅在已登记的 R02 raw、W06 原件目录或历史验收包中寻找 qiguang-c03-keyposes-r01-p04-wait-e02.png；若 W06 用别名，按 SHA-256 找到同字节原件。预期 1,094,493 bytes，SHA-256 6f92e596c5d9804dea592ac2154822a913cd96d6528047f4c6f2145affcc9646，1086×1448、8-bit RGBA。不要使用 synthetic 图片、舞台截图或对照板裁图。

核对大小、摘要和完整解码后，逐字节复制到仓库外当前账户可写的新交付目录，保留原文件名；写一份私有 JSON 回执，记录实际来源、解码结果与复制前后摘要。回报可直接附给 ChatGPT 的 PNG 路径并让用户上传这一张。W01 已在制作会话中，B06 不属于当前必需输入。此次只读核验和原件复制不需要四组门禁、不提交私有图片，也不关闭 #109；找不到时列出已检查的素材目录和缺件即可。
```

## 1. 目标、基线与必读资料

首张工作装持书图以已验收 W01 的身份、衣装和落点为基准，以基础装 P04 的真实书形、托手和书脊关系为对照。当前制作会话已有 W01，缺 P04，所以先回传原件；完成后由制作会话实看并生成 WP01。

启动 main 为 `0e459a69de5452f13c2673d3bf44df617a190cb2`，已包含 W01 验收和 A11。读取最新远端并保留后续成果，原件整理使用当前登录账户的仓库外目录。

必读：

- `AGENTS.md`、`CONTRIBUTING.md`、[本地门禁](../../delivery/ci-cd.md)。
- [本轮 brief](../qiguang-work-book-production-brief.md)、[外观总览](../README.md)、[交付计划](../delivery-plan.md)、[衣装体系](../outfit-system.md)、[Q 版规格](../chibi-design.md)与[美术质量验收](../asset-quality-standard.md)。
- [W01 已验收报告](../../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)、[C03 原件审阅索引](../qiguang-c03-review-index.json)、[P04 所属关键姿势报告](../../quality/qiguang-keyposes-timing-c03-r01-2026-11-26.md)。

## 任务 A：当前执行原件回传

### A1. 确定输入

| 项目 | 必须匹配 |
|---|---|
| 原文件名 | `qiguang-c03-keyposes-r01-p04-wait-e02.png` |
| 字节数 | 1,094,493 |
| SHA-256 | `6f92e596c5d9804dea592ac2154822a913cd96d6528047f4c6f2145affcc9646` |
| PNG | 1086×1448、8-bit、RGBA，完整解码成功 |

从已登记的 R02 `raw/`、W06 已验收原件目录或历史交付 ZIP 定位。先按文件名查找；目录中若使用别名，再仅对这些素材目录中的 PNG 计算摘要。限定已登记目录，不全盘扫描私人文件。ZIP 内找回时先核 CRC，按目标成员原始字节提取，不经过图片编辑器。

索引中的语义 ID 是 `keypose.P04`，来源 JSON 字段为 `/file_audit/snapshot/assets/4`。本任务只核一张原件，使用下方单文件脚本；不调用要求六张 `keyposes` 全组齐备的 `verify-review-index --group keyposes --require-assets`。

W06 合成包不符合原画输入要求。名字相同但摘要不同的文件保留原状，另记不匹配，不覆盖已验收原件。B06 的低眼阅读姿势留待后续制作，此次无需整理整个 R02 包。

### A2. 核验与逐字节复制

将 `ART_W04_P04_SOURCE` 指向已找到的单个原件，将 `ART_W04_P04_OUT` 指向仓库外**尚不存在**的新目录；其父目录由当前账户创建并确认可写。以下脚本需要 Pillow，作用只有读取、完整解码、按原字节复制和写私有回执：

```sh
python3 - <<'PY'
from pathlib import Path
from PIL import Image
import hashlib
import io
import json
import os

source = Path(os.environ['ART_W04_P04_SOURCE']).expanduser().resolve()
output = Path(os.environ['ART_W04_P04_OUT']).expanduser().resolve()
name = 'qiguang-c03-keyposes-r01-p04-wait-e02.png'
expected_sha = '6f92e596c5d9804dea592ac2154822a913cd96d6528047f4c6f2145affcc9646'
raw = source.read_bytes()
sha = hashlib.sha256(raw).hexdigest()
assert len(raw) == 1094493, 'P04 byte count mismatch'
assert sha == expected_sha, 'P04 SHA-256 mismatch'
assert raw[:8] == b'\x89PNG\r\n\x1a\n', 'Expected PNG'
assert raw[24:26] == bytes([8, 6]), 'Expected 8-bit RGBA PNG'
with Image.open(io.BytesIO(raw)) as image:
    image.load()
    assert image.size == (1086, 1448), 'P04 canvas mismatch'
    assert image.mode == 'RGBA', 'P04 mode mismatch'
output.mkdir(exist_ok=False)
target = output / name
with target.open('xb') as stream:
    stream.write(raw)
copied_sha = hashlib.sha256(target.read_bytes()).hexdigest()
source_after_sha = hashlib.sha256(source.read_bytes()).hexdigest()
assert copied_sha == source_after_sha == expected_sha
receipt = {
    'kind': 'qiguang-work-book-reference-intake',
    'issue': 109,
    'source': str(source),
    'target': str(target),
    'bytes': len(raw),
    'sha256': sha,
    'source_sha256_after': source_after_sha,
    'copied_sha256': copied_sha,
    'width': 1086,
    'height': 1448,
    'png_bit_depth': 8,
    'png_color_type': 6,
    'mode': 'RGBA',
    'full_decode': True,
    'reencoded': False,
}
(output / 'intake.json').write_text(
    json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'png': str(target), 'receipt': str(output / 'intake.json'),
                  'sha256': copied_sha}, ensure_ascii=False))
PY
```

私有 `intake.json` 可保留本机来源路径；公开回写只登记源目录类别、文件名和摘要。该脚本不生成新画稿、不重编码图片，也不替代收到附件后的实际目视。

### A3. 交付与回报

向用户给出一张可直接作为附件上传的 PNG，以及本机回执路径。回报原件来源类别、文件名、字节数、SHA-256、1086×1448 RGBA 完整解码和复制前后摘要一致。用户将这张 PNG 附到当前制作会话后，制作方再核对并实看。

任务 A 完成条件是原件找到、校验通过、原字节副本可交付。此时 #109 保持开放，WP01 生成与验收仍待后续；只做原件读取和复制不要求重跑项目四组门禁。若对仓库文档另作提交或准备合并，继续遵循 `AGENTS.md` 的门禁要求。

## 任务 B：收到 WP01 候选后再执行

### B1. 输入与静态专项

先读取实际交付清单，核对 W01、P04、WP01 的文件名、字节、摘要、完整画布及解码。WP01 的摘要以生成后的实际记录为准，当前没有候选摘要。

复用现有 `index.html` single 入口。从仓库根执行候选捕获，`ART_W04_WP01_SOURCE` 指向最终候选原图，输出为仓库外新目录：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$ART_W04_WP01_SOURCE" \
  --output-dir "$ART_W04_BOOK_EVIDENCE/wp01-static" \
  --layout single --with-guides
```

WP01 产生两档四背景 8 对与浅底参考线 2 对，共 10 对实际 PNG/UI JSON。逐张实看同角色身份、E02、短袖端口、前臂／腕饰、托手与书脊遮挡、深底边缘和脚底。三图并排板仅作离线对照，不按固定 4×2 表情表导入。

### B2. 同舞台比较

两档 × 浅／深背景合计 4 轮（每种组合 1 轮）W01→WP01→W01，每轮三步保存真实 UI JSON 和原尺寸截图，共计划 12 对；核对返回 W01 与同页同档首张截图像素一致。再在两档浅／深底分别点选 P04 与 WP01，计划 8 对，核对书形、书位、手与书的接触关系及衣装变化。实际数量和任何补拍按真实结果回写。

两档为 186×248、372×496 CSS px，记录真实 DPR、缩放和截图整数外包围。single 导出 `expression: null`、`source.expressionOrder: null`，`source.frame` 是完整原图；E02 由原画确认，保留真实 JSON。静态姿势的往返不记为连续取放书动画。

观察头顶、脸宽与双靴，量化候选相对 W01 的差异。书宽、开合和托手侧别依据已收到并实看的 P04 记录，不能用提示词代替结果。记录静态导入、减少动态、失败保留、真实重载和关页清理；原图、UI JSON、截图和观察分别保存。页面错误与外部请求按实测填写。

### B3. 回写与合并

将实际输入、原画观察、截图和 UI JSON 数量、局部遮挡与落点测量、修订结论写入 `docs/quality/qiguang-work-book-c03-r01-2026-11-27.md` 及同名 JSON，更新 brief、制作导航与 #109。私有 PNG、截图及绝对路径留仓库外。完成此静态姿势不会自动完成工作装表情、取放书过渡、分层或生产接入。

修复阻断项并完成 DCO 提交后，在最终干净 head 执行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 scripts/local_checks.py --output-parent "$ART_W04_BOOK_EVIDENCE/checks"
```

记录 `contracts / synthetic / art-preview / native-workshop` 四组退出码、实际平台、运行前后 SHA、`clean_commit`、证据位置和 `summary.json` 摘要。适用原画专项及最终四组均通过、PR head 与受测 SHA 一致后，按既有授权合并并关闭 #109，核对合并树与受测树相同。GitHub Actions 保持关闭；本切片不安排新的 1800 秒常驻。

任务 B 回报：启动／取证／受测／合并 SHA，三图输入摘要，原画观察和实际证据数量，手袖书遮挡结论，控制与退出，四组结果及下一项工作装制作。尚未执行的项目继续如实保留状态。
