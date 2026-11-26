# 角色素材独立预览器（v0.3）

一个可以直接打开的本地素材检查工具，用于查看项目正式角色图稿、表情板与动作帧。默认使用无角色的空白舞台；只有导入项目原始素材后才显示角色，避免自制占位图被误认为正式设计。工具与素材各自版本化，按[外观独立演进方式](../../../docs/art-direction/independent-evolution.md)持续迭代。

## 运行

直接在浏览器打开本目录的 `index.html`。运行页面无需构建、npm 安装或后端服务；也可在仓库根目录执行：

```sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory spikes/avatar/art-preview
```

然后访问 `http://127.0.0.1:8080`。页面不连接 Core、DSH 或应用 Renderer。

## 一次检查怎样进行

1. 页面初始为空白舞台，不展示任何自制角色。导入项目 Release 中的正式 PNG、WebP、JPEG 图片；按素材选择“单图”或“4 × 2 表情板”。
2. 先在 **186 × 248 CSS px** 舞台查看，再使用 **372 × 496 CSS px** 放大视图看细节。舞台始终是 3:4，图像保持原比例完整放入。
3. 切换浅色、深色、中灰、棋盘背景，打开安全区与脚底参考，观察轮廓、留白和透明边缘。
4. 对表情板逐一切换八表情；需要查看演出示意时手动播放，随时停止，并检查减少动态行为。
5. 导出检查记录，将 JSON 与所用图稿、截图及文字观察一起保存。结果按[美术质量验收](../../../docs/art-direction/asset-quality-standard.md)对应场景登记。

浏览器的 CSS px 是工具检查单位，不是 macOS 逻辑点或纹理像素的测量结果。放大视图不替代原生 186 × 248 逻辑点下的 1×/2× backing scale 检查；iPhone 舞台另行验证。

## 素材与布局

| 来源 | 可以检查什么 | 使用方式 |
|---|---|---|
| 空白舞台 | 检查画布、背景、安全区与脚底参考线，不显示角色 | 默认状态；导入正式素材后开始视觉检查 |
| 概念单图 | 角色轮廓、配色、留白、透明边缘和小尺寸可读性 | 单图保持原表情，不用 CSS 补造未绘制的表情 |
| 4 × 2 表情板 | 八张原画之间的脸型、头身比例、位置和表情差异 | 按等大画格提取，保持各格原始构图 |

本地导入支持 `.png`、`.webp`、`.jpg` / `.jpeg`，单个文件不超过 **20 MiB**；空文件、格式不符或无法解码的图片会提示修正。表情板的像素宽度须能被 4 整除、高度须能被 2 整除，确保每格完整。

表情板采用 **4 列 × 2 行、从左到右再到下一行**的固定顺序：

| 行 | 第 1 列 | 第 2 列 | 第 3 列 | 第 4 列 |
|---|---|---|---|---|
| 上行 | 自然微笑 | 平静 | 惊讶 | 害羞 |
| 下行 | 鼓腮 | 闭眼轻笑 | 认真 | 委屈 |

推荐每格使用相同的 3:4 透明画布，此时整张表情板为 3:2。画格之间不加标题栏、外边距或间隔，避免把文字与装饰切进角色图。工具不会按每格可见像素重新裁切居中；源稿自身的尺度与锚点差异应保留供检查。

脚底参考为归一化坐标 **(0.50, 0.92)**，外廓检查区为横纵向 **0.04–0.96**，沿用[Q 版制作建议](../../../docs/art-direction/chibi-design.md)。参考线用于对照，不会自动移动或修正图稿。

## 动态与可访问性

页面初始静止，循环选项默认开启。选择动作和开始播放是分别控制的，可随时停止。用户开启减少动态或系统设置要求减少动态时，保持静态显示。隐藏页面时停止演出；重新可见且播放请求仍有效时从头播放。手动停止会清除播放请求，直到再次点击播放才启动。

导入素材后的 CSS 整体位移仅为检查舞台和动画控制的示意，不是逐帧动画、真实衣装、骨骼、口型或 Live2D 模型的交付证据。空白舞台本身不含任何角色图稿。

## 检查记录

导出文件记录工具版本 `previewVersion`、当前素材名称与布局、源图尺寸、画布与显示尺寸、背景、参考线、表情、动作、播放和减少动态状态，不包含图像内容、blob URL 或本地文件路径。检查设置使另一次查看能够复现当时环境；图像观察、问题判断和 ART-QA 结果另行填写。

该 JSON 是预览器自身的工作记录，`schemaVersion` 只表示此记录格式版本。它不属于生产资源 manifest、Core 事件或应用接口；导出也不应用外观到主程序。正式资源的安装和应用继续按[Asset Pipeline](../../../docs/specifications/asset-pipeline.md)与[Binding](../../../docs/specifications/outfit-and-presentation-binding.md)完成。

## 批量保存同一候选的审阅证据

`capture-review.cjs` 复用真实页面的文件导入、尺寸/背景/表情控件和 JSON 导出，固定 DPR 为 1，保持静止。默认 `--layout single` 生成两档尺寸 × 四种背景的 **8 张舞台 PNG 与 8 份原始 UI JSON**，文件名保持 `1x-light.png` 等原有形式。默认关闭参考线；`--with-guides` 另加两档浅色背景的参考线对照，归为辅助证据。

运行需本目录已有 Playwright 开发依赖与 Chromium，安装方式见下节。`ARTWORK_PNG` 指向仓库外的候选 PNG，`PRIVATE_REVIEW` 为仓库外的新目录或空目录，其父目录须已存在。在仓库根目录执行：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$ARTWORK_PNG" --output-dir "$PRIVATE_REVIEW" --with-guides
```

纯图稿的八格表使用可选 `--layout sheet-4x2`，顺序为 `smile`、`calm`、`surprise`、`shy`、`pout`、`laugh`、`serious`、`sad`，对应上表从左到右的 E01–E08。每次通过页面表情按钮选择原格，生成 **8 表情 × 2 档尺寸 × 4 背景 = 64 组** PNG 与原始 UI JSON；`--with-guides` 另加 **16 组**浅底参考线辅助证据。

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$EXPRESSION_SHEET_PNG" --output-dir "$PRIVATE_SHEET_REVIEW" \
  --layout sheet-4x2 --with-guides
```

八格输入必须宽度可被 4 整除、高度可被 2 整除；不符合时明确失败，不退回单图捕获。每格保持完整画布和透明留白，不做 alpha 裁紧或重定位。带 E01–E08 标题、文字说明或间隔的审阅拼板应作为另一份展示文件，不能作为此命令的等分输入。输出以表情 ID 为前缀，例如 `calm-1x-light.png` / `.json`；每组记录 `expression`、零起始 `expression_index` 及真实 UI 导出的 `source_frame`，并核对其与所在格的像素坐标一致。

工具通过 `file:` 打开本目录页面，不启动服务或连接 Core。输入 PNG 限 20 MiB；拒绝仓库内输入、仓库内输出、输出符号链接和非空目录，不覆盖源图或旧证据。失败时保留已有输出及 `manifest.json` 的阶段状态，并关闭浏览器。环境使用已安装的系统 Chromium 时，可设置既有测试同样使用的 `AVATAR_PREVIEW_BROWSER_EXECUTABLE`；默认临时目录不可写时，将 `TMPDIR` 指向本机可写目录，不更改系统权限。

`manifest.json` 记录输入文件名、SHA-256、字节数、实际解码尺寸与布局，代码提交及工具源码摘要，浏览器/Playwright 版本、headless、DPR、实际 CSS 边界，以及每张截图和 UI JSON 的大小与摘要。八格模式另记每格尺寸和表情顺序。它不包含图像内容或绝对私有路径。导出源码快照缺少 Git 元数据时，可传 `--source-commit FULL_COMMIT_SHA`；有 Git HEAD 时该值必须一致。工作树有工具改动时如实标记，并以所列源码摘要绑定实际执行版本。

186 × 248 / 372 × 496 始终指 CSS 舞台。页面布局可能让舞台位于分数 CSS 坐标，Playwright 的元素截图会向外取整数像素边界，因此前者可能得到 187 × 249 PNG px，放大档同理，均按 manifest 实测。工具保留原始截图，记录视口 `css_bounds`、文档坐标与滚动量、按 Playwright 1e-3 CSS px 容差算出的 `integer_enclosure_px`、实际 `width_px` / `height_px` 和 `rounding_delta_px`。实际 PNG 尺寸必须与所算外包围一致，每轴差值还须为 0 或 1 px；不对位图重采样、缩放或裁改来匹配标签。

`status: complete` 仅表示所选布局的 8 或 64 组捕获完成；`visual_status` 始终从 `pending` 开始。后续人工或视觉审阅需关联同一输入摘要，单独记录身份、边缘、构图与修订结论。Pillow 等文件检查中的 alpha 测量也单独保留。舞台截图不是原生、物理 2× 显示器、iPhone 或动作验收；现页面只有浅/深/灰/棋盘四种背景，外部合成桌面对照另行注明来源。

## 验证与后续接入

运行开发测试需 Node.js 22 或更高版本。在仓库根目录执行纯逻辑检查：

```sh
node --test spikes/avatar/art-preview/tests/core.test.cjs
```

浏览器回归使用 Playwright。进入本目录后执行；首次运行先安装 Chromium：

```sh
npm ci
npx playwright install chromium
npm run test:browser
```

这些依赖仅用于开发检查，直接打开预览页面不需要安装。[本地检查入口](../../../scripts/local_checks.py)的 `art-preview` 组运行相同检查，并在本次证据目录的 `avatar-art-preview/` 下保存截图及执行记录。测试覆盖启动、状态与键盘操作、固定画布、播放/减少动态、图片导入和表情裁切、异步加载、窄屏及导出；实际结果以对应提交的执行记录为准。

批量工具回归保留默认单图的 8 组与 2 组辅助证据；八格专项使用不同颜色的合成画格，核对 64 组主视图、16 组辅助视图、逐格源坐标、原始截图像素颜色及不可整除输入的失败清理。该合成测试证明实际裁切与记录对应，不评价角色表情的美术质量。开发中可运行 `python3 scripts/local_checks.py art-preview --output-parent "$LOCAL_CHECK_EVIDENCE"`；合并前在最终干净提交上执行完整 `python3 scripts/local_checks.py --output-parent "$LOCAL_CHECK_EVIDENCE"`，按[本地门禁](../../../docs/delivery/ci-cd.md)记录四组退出码、平台与 SHA。GitHub Actions 保持关闭。

v0.2 在提交 `9427a9e` 的 CI 中通过 **6 项逻辑测试与 8 项 Chromium 场景**，并已抽查桌面、窄屏、闭眼与图片导入截图。环境、运行链接、JSON 快照和覆盖范围见[工具复核记录](../../../docs/quality/avatar-art-preview-review-2026-11-24.md)。

本轮修复 v0.1 的 SVG 启动与尺寸处理，并补充图片导入和静止控制。原生接入时再验证目标 Renderer 的加载、最新 generation 首帧提交、失败保留旧外观、停止/减少动态和平台显示结果。

工作进度见[ART-W08 交付计划](../../../docs/art-direction/delivery-plan.md)。栖光图稿始终作为概念候选标识；官方采用与默认选择由 OD-041 记录，当前 DeepSeek 默认与八款工坊外观保持现状。
