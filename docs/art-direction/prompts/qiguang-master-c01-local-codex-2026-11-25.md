# 栖光首轮母版 · 本地 Codex 接收与静态复核任务

**日期：2026-11-25 · 工作包：ART-W05 / ART-W02 · 继续使用 [Issue #61](https://github.com/lgw2023/U-AETHERIA/issues/61)。**

以下任务可整体复制给本地 Codex。候选文件与本轮已执行结果以交付清单、制作 brief 和审阅记录为准；下面的操作步骤不是新的通过结论。

---

## 1. 目标与基线

接收美术负责人本轮交付的栖光女性全身透明母版候选，校验来源、文件与 alpha，复核桌宠小尺寸显示，并回写具体修订结论。此提示词文件名中的 C01 表示首轮任务，实际候选已迭代到 **C03**，不得混写版本。本轮先稳定一个母版；未选定前不扩展八表情、动作或原生映射。

已核对主线为 `3cc280146bb0a213ca71527690321fd5ad0978e9`，包含 PR #64 的正式参考核验和造型对照。开始时读取最新 `AGENTS.md`、`CONTRIBUTING.md`，检查工作树并整合后续 `main`，保留已有成果。继续阅读：

- `docs/art-direction/qiguang-master-production-brief.md`、`official-character.md`、`chibi-design.md`。
- `docs/art-direction/qiguang-reference-assets.json`、`docs/quality/qiguang-reference-intake-2026-11-25.md`，以及 `docs/quality/qiguang-master-candidate-2026-11-25.md` 和同名 JSON。
- `docs/art-direction/asset-quality-standard.md`、`delivery-plan.md`、`independent-evolution.md`。
- `spikes/avatar/art-preview/README.md`；涉及后续原生接入时再读 `spikes/avatar/pet/README.md`。

**正式 Release 原件已在本机取得、校验并查看，见输入核对报告第 7 节，不重置为缺图或未核验。** 本轮 ChatGPT 又收到并查看了两张上传副本；其字节与 Release 原件不同，独立登记如下，不能覆盖原件摘要，也不能仅凭尺寸相同声称像素完全相同：

| 本轮上传副本 | 字节数 | SHA-256 | 解码 |
|---|---:|---|---|
| REF-01 设计规格海报 | 3269543 | `17b4b768222bb58663c203e13391038739cd609f0cd652c2dd81e6063825002e` | PNG · RGBA · 1536 × 1024 |
| REF-02 项目更新板 | 3415605 | `bd0389b9071c14aeb6370b1afb7d81295fe7b3aaacaac965094840ab17e2eaaf` | PNG · RGBA · 1536 × 1024 |

本阶段从接收候选开始，不重复要求下载原图。复核需要的文件若未随交付抵达，只说明缺少的那一件并请求补充，保留已有核验结论。

## 2. 接收候选与文件检查

本轮重点候选为 `qiguang-master-c03-e02-raw.png`：1086 × 1448 RGBA PNG，1081243 字节，SHA-256 为 `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`。生成方式、实际 prompt、输入参考版本、入口和审阅结论取本轮交付记录。PNG 和含角色截图保留在仓库外；源码仓库保存文本记录与链接。保留生成原件，派生检查稿单独命名，不自动裁紧、重居中、改颜色或覆盖母版。

将 `QIGUANG_CANDIDATE` 设为实际收到的候选 PNG，`QIGUANG_REVIEW_EVIDENCE` 设为仓库外本次新建的证据目录。在已有 Pillow 的 Python 环境执行以下只读图像检查，结果写入该目录：

```sh
python3 - "$QIGUANG_CANDIDATE" "$QIGUANG_REVIEW_EVIDENCE" <<'PY'
from hashlib import sha256
from pathlib import Path
import json
import sys
from PIL import Image

source, output = Path(sys.argv[1]), Path(sys.argv[2])
data = source.read_bytes()
with Image.open(source) as image:
    image.verify()
with Image.open(source) as image:
    image.load()
    original_alpha = "A" in image.getbands() or "transparency" in image.info
    alpha = image.convert("RGBA").getchannel("A")
    histogram = alpha.histogram()
    report = {
        "file": source.name, "sha256": sha256(data).hexdigest(),
        "size_bytes": len(data), "format": image.format,
        "mode": image.mode, "dimensions_px": list(image.size),
        "source_has_alpha": original_alpha,
        "transparent_pixels": histogram[0],
        "partial_alpha_pixels": sum(histogram[1:255]),
        "opaque_pixels": histogram[255],
        "nonzero_alpha_bbox_xyxy": alpha.getbbox(),
    }
output.mkdir(parents=True, exist_ok=True)
with (output / "candidate-file-inspection.json").open("x", encoding="utf-8") as stream:
    json.dump(report, stream, ensure_ascii=False, indent=2)
    stream.write("\n")
print(json.dumps(report, ensure_ascii=False, indent=2))
if (report["format"] != "PNG" or not original_alpha or histogram[0] == 0
        or report["nonzero_alpha_bbox_xyxy"] is None):
    raise SystemExit("Candidate requires a nonempty PNG with actual transparent pixels; inspect before acceptance.")
PY
```

核对实算 SHA 与交付记录一致。alpha 包围盒只是测量，不是脚底位置，也不自动证明透明边缘合格。模式转换仅用于内存测量，不改写源图。记录实际尺寸；本轮 1086 × 1448 符合 3:4，744 × 992 仅为工作建议。后续若出现不同画布，说明真实尺寸及留白，不改写原件或冒记尺寸。

## 3. 使用现有预览器复核

从仓库根目录运行：

```sh
python3 -m http.server 8080 --bind 127.0.0.1 \
  --directory spikes/avatar/art-preview
```

打开 `http://127.0.0.1:8080`，通过“导入本地 PNG / WebP / JPEG”（`#artworkFile`）载入实际候选，布局保持“单图”。文件不超过 20 MiB；页面实际解码后以 `contain` 将整个源画布等比居中，保留透明留白，不按角色包围盒裁切。初始静止，保持停止状态审阅。

完成 **两档尺寸 × 四种背景** 的 8 组对照：

| 控件 | 设置 |
|---|---|
| `button[data-scale="1"]` / `[data-scale="2"]` | 186 × 248 / 372 × 496 **CSS px**；窄屏横向滚动，画布不会缩小 |
| `[data-background="light"]` | 浅色 `#f3f0e8` |
| `[data-background="dark"]` | 深色 `#18232e` |
| `[data-background="gray"]` | 中灰 `#808080` |
| `[data-background="checker"]` | 棋盘 `#ecedeb` / `#c4c9c7`，16 CSS px 图案单元 |
| `#safeArea` | 参考线开关；脚底 (0.50, 0.92)，安全区 0.04–0.96 |

先保存不遮挡角色的舞台截图，再补参考线对照。记录浏览器版本、缩放、设备像素比和实际 CSS 舞台尺寸；截图像素数与 CSS px 分开说明。预览器没有“合成桌面”第五种背景或背景图上传入口；如另做复杂背景对照，单独标注外部合成方式和来源。

批量证据使用本轮新增 CLI，不必逐组手工下载。设置 `ARTWORK_PNG` 为候选实际路径，`PRIVATE_REVIEW` 为仓库外新目录或空目录（父目录已存在），从仓库根目录执行：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$ARTWORK_PNG" --output-dir "$PRIVATE_REVIEW" --with-guides
```

它经真实 UI 控件导入候选，固定 DPR 1、保持静止，产出 8 组舞台 PNG 与真实导出 JSON，另加 2 组浅底参考线辅助证据。`manifest.json` 关联输入 SHA/尺寸、源码提交与摘要、浏览器版本、实际 CSS 边界及各文件摘要；状态为 `complete` 仍只代表捕获完成，视觉判断默认 `pending`。工具需要 Playwright 与已安装 Chromium；如本轮云端执行未成功，按实际失败阶段记录，由本机运行后补证，不沿用合成截图冒充。

186 × 248 / 372 × 496 始终指 CSS 舞台。元素位于分数 CSS 坐标时，Playwright 截图向外取整数像素边界，PNG 每轴可能多 1 px。核对 manifest 中的实际 `css_bounds`、文档坐标与 `integer_enclosure_px`：PNG 尺寸须与按 1e-3 CSS px 容差计算的外包围一致，`rounding_delta_px` 每轴限 0 或 1。保持原始位图、不重采样；不要把 187 × 249 PNG 标作 186 × 248 PNG。

本轮如已附离线 PDF 固定尺寸校样及目视记录，保留其离线校样范围；它们可以支持对应美术观察，但不填作这个 CLI 的浏览器捕获成功记录。CI 对合成图的捕获同样只证明工具能力。

人工单次复查仍可点击“导出检查记录 JSON”（`#exportReview`）。其 `previewVersion` 保持真实导出值，不手动改号。文件 alpha 检查与美术判断另外保存，并关联同一候选摘要。

## 4. 美术判断与修订交接

按当前 brief 核对参考中的女性身份、短发及浅色发梢、头顶翘发、星饰与腿带左右、紫金眼色序、基础装分区，以及完整头饰/衣摆/双脚。具体取舍服从已核验的两图对照，不从历史中性稿添加特征。

先判断 186 × 248 下的脸部、眼睛、轮廓和衣装辨识，再在 372 × 496 检查边缘。记录可见白边/黑边、烘焙残底、杂点、脸型偏差、肢体/手指问题、脚底位置和留白。脚底使用实际接地点，面部区域与头身比例从真实候选测量。

填写 ART-QA-01（身份）、02（透明边缘）、03 的静态构图部分、14（版本/交付）、15（来源）。单张图不覆盖跨帧连续性，浏览器审阅不覆盖原生、物理 2× 或 iPhone。分别给出“已生成”“文件检查”“工具捕获”“视觉审阅”“母版是否选定”状态；已有本轮结果可复核后引用，不冒充新的执行。

有具体偏差时，给美术负责人提供带部位的修订清单，使用 imagegen/绘图能力修订并保留下一候选版本。本地 Codex 负责核验和工具衔接；没有图像制作能力时不使用 CSS、SVG 或改色代码伪造美术修订。母版选定前保持八表情与原生映射待办。

## 5. 回写、验证与回报

更新本轮制作/审阅记录、brief、交付计划和 Issue #61，引用实际候选版本、图稿与证据入口。Release 原件、上传副本、生成原件、派生检查稿各自保留来源与摘要；不要把 PNG、截图或编码图像提交源码。

文档变更执行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
```

`public_guard.py` 检查 Git 跟踪清单；新文本纳入待提交清单后复查。新增捕获 CLI 执行 `node --check spikes/avatar/art-preview/capture-review.cjs`，用外置候选完成一次实际捕获，并确认仓库内/非空输出目录被拒绝；保留实际结果。仅当进一步改动预览器 UI/布局时运行 `node --test spikes/avatar/art-preview/tests/core.test.cjs` 及该目录的 `npm run test:browser`，合成结果与候选视觉审阅分别记证。本轮不改运行时，完整常驻不属于完成条件；DeepSeek 与 A3 的已验收行为保持原记录。

提交/PR 沿用项目 DCO、适用 CI 与既有合并授权。最终回报：**实际基线与变更 → 实际候选版本/来源/摘要/尺寸/alpha → 8 组审阅和问题部位 → 母版选定或下一修订 → 验证/Issue/PR → 下一阶段任务词**。只按实际完成内容更新状态；结果留在仓库与对应 Issue 中。
