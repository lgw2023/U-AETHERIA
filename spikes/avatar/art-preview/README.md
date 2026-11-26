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

## 关键姿势分镜页（pose-0.1）

直接打开 [pose-preview.html](pose-preview.html)，或使用上文的本地服务后访问 `/pose-preview.html`。这是 [ART-W03 / #77](https://github.com/lgw2023/U-AETHERIA/issues/77) 的独立制作入口。它将已绘制的全身 PNG 按计划时长离散切换，保留当前 `index.html` 的单图、八表情与 CSS 演示行为。

默认空白、无自动播放或重复。页面不生成中间帧，不做交叉淡化、整图摇摆或缩放呼吸。取书、收书、眨眼和视线动画尚未提供；“进入/保持/退出”是分镜阶段标签，不能当作已画完的连续动作。六张身体候选均以 C03 的 E02 平静脸为制作基准；本页不改画表情，也不接入 Core、生产 Binding 或原生播放器。

### 输入与静态检查

一次或分批选择本地 PNG。文件名用独立的 `P00`–`P05` 片段，例如 `qiguang-P03-r01.png`；原始 `qiguang-master-c03-e02-raw.png` 直接识别为 P00，不必改名。每张最多 20 MiB，同一批次不能包含同一姿势的两个版本。已选择的整批文件均解码并计算 SHA-256 后才一起生效。每次非空选择立即使前一待载入批次失效，即使新选择的格式、命名或重复检查不通过；失败保留先前已确认素材，旧批次稍后完成也不能覆盖。

| ID | 制作姿势 | 本轮用途 |
|---|---|---|
| P00 | C03 / E02 待机原件 | 站姿基准和 Stop 回退 |
| P01 | 轻回应 | 静态回应关键姿势 |
| P02 | 思考 | 静态思考关键姿势 |
| P03 | 工作翻页 | 手与书的操作姿势，不宣称已完成翻页动画 |
| P04 | 同书等待 | 保留 P03 的书和持物位置 |
| P05 | 空手休闲 | 静态放松姿势 |

制作画布基线为 **1086 × 1448 px**。工具完整 contain 原图，不裁透明区、不重定位、不重新导出图像。其他尺寸仍可检查，但清单会显示尺寸差异，导出 `matchesCanvas: false`；不能因此将统一画布验收标为通过。单独点选任一已载入姿势会取消旧分镜，并无限静态保持，播放调度器为零。

舞台为 186 × 248 / 372 × 496 CSS px；背景为浅、深、灰、棋盘格；参考线沿用原预览器。放大舞台仍不等于原生 backing scale 或物理 2× 屏。新 PNG 的两档四背景与参考线捕获继续使用下文 `capture-review.cjs --layout single --with-guides`，不新增第二套静态截图入口。

### 固定单次时间表

下列毫秒数是首轮分镜试播值，定义在 `pose-preview-core.js`。图像在相邻阶段边界硬切；退出段可能只保持同一张静态图。播放前须载入分镜使用的姿势及 P00。

| 脚本 ID | 进入段 | 主姿势保持 | 退出段 | 总时长 / 自然终态 |
|---|---|---|---|---|
| `response` | P00 · 240 ms | P01 · 900 ms | P00 · 260 ms | 1400 ms / P00 |
| `thinking` | P00 · 240 ms | P02 · 1800 ms | P00 · 260 ms | 2300 ms / P00 |
| `work` | P04 · 300 ms | P03 · 1400 ms | P04 · 300 ms | 2000 ms / P04 |
| `wait` | P03 · 180 ms | P04 · 1800 ms | P04 · 220 ms | 2200 ms / P04 |
| `leisure` | P00 · 300 ms | P05 · 1600 ms | P00 · 300 ms | 2200 ms / P00 |

工作从已持书的 P04 开始，等待结束也保留书。静态点选 P00 与持书姿势之间仍是切镜，不表示取书/收书原画已经完成。当前没有工作预备的额外帧；后续补帧按实际美术交付单独登记。

| 控制 | 本页行为 |
|---|---|
| 暂停 / 恢复 | 暂停保留当前姿势和游标，清除调度器；明确恢复后从该游标继续。 |
| 改选姿势或脚本 | 取消旧分镜；旧回调不能提交画面。选择脚本本身不开始播放。 |
| Stop | 清除播放请求和暂停游标，回 P00；改变背景、尺寸等不会重新播放。 |
| 隐藏 / 重新可见 | 隐藏时取消分镜，保留当时静态姿势；重新可见不自动续播。 |
| 用户 / 系统减少动态 | 取消分镜，静态替代依次为 P01/P02/P04/P04/P05；关闭设置不自动续播。系统要求仍开启时不能播放。 |
| 自然结束 / 退出页面 | 结束后静态保持表中终态，无循环；退出清理调度器及本地 Blob URL。 |

此暂停游标用于审阅分镜，不改变原生 WorkshopPlayer 的既有停止、暂停或隐藏规则。

### 导出与实际页面取证

导出为 `kind: key-pose-animatic`、`previewVersion: pose-0.1` 的工作记录，包含以下内容：

- `sources`：姿势、原文件名、字节数、SHA-256、实际尺寸和画布匹配标记。
- `currentSource`：当前姿势的摘要与完整源矩形；`canvas`：CSS 尺寸、contain、背景及参考线。
- `script`：所选分镜的计划段落；`playback`：实际姿势、阶段、游标、控制状态、播放代次、可见性、减少动态和调度器状态。
- `events`：最多最近 250 条初始、载入、阶段与控制记录，同时标明总数与丢弃数。`atMs` 为页面内单调时钟；`timelineElapsedMs` 到达计划终点时截断，`observedElapsedMs` 保留本页实际观测时间。
- `environment`：浏览器 UA、DPR、页面协议。可选 `sourceCommit` 是取证者填写的 40 位 SHA，页面不会自行验证 Git，需外层证据清单另行绑定实际提交和源码摘要。

记录不包含图像、Blob URL 或绝对本机路径，`visualStatus` 始终为 `pending`。原图目视和阶段完成结论另行填写。不要把“存在一张可显示图”当作角色识别点或原画合格的自动判断。

没有新增时序捕获 CLI。实际原画的时序复核通过此页真实控件操作；本机需要批量留证时，可用仓库外一次性 Playwright 脚本，按实际显示的阶段截图并点击“导出当前记录 JSON”，不能用构造的 JSON 替代 UI 输出。稳定控件为 `#poseFiles`、`button[data-pose]`、`#scriptSelect`、`#playSequence`、`#pauseSequence`、`#resumeSequence`、`#stopSequence`、`#poseReduceMotion`、`#poseGuides`、`#exportPoseReview`；舞台为 `#poseCanvas`，原图节点为 `#poseImage`。舞台数据属性包含 `data-pose`、`data-status`、`data-phase`、`data-run`、`data-scheduler-active`。

实际取证至少保存完整单次分镜，以及进入/保持/退出阶段的改选和 Stop；另验证暂停恢复、隐藏恢复、用户与系统减少动态。采用合成 `visibilitychange` 或浏览器媒体模拟时，明确标为模拟，不写成真实 OS 睡眠/显示器验收。截图保留整数外包围原尺寸，取证清单绑定源图和源码摘要。

### 开发验证

纯时序检查：

```sh
node --test spikes/avatar/art-preview/tests/pose-preview-core.test.cjs
```

安装过现有 Playwright / Chromium 后，在仓库根目录可执行新页面专项：

```sh
node --test spikes/avatar/art-preview/tests/pose-preview-browser.test.cjs
```

`npm test` 和 `npm run test:browser` 已同时纳入原入口与分镜入口测试，因此既有 `scripts/local_checks.py art-preview` 无需更改框架即可覆盖新增测试。新浏览器检查使用合成 PNG 与可控时钟，核对真实页面的导入、切图、暂停/停止/隐藏/减少动态、批次竞态、导出及 Blob 清理；它不评价原画，也不代替正常速度的实际分镜目视。设置 `AVATAR_PREVIEW_ARTIFACTS` 时，新测试写入其 `key-pose/` 子目录，避免覆盖原入口证据。测试实际结果以对应提交的执行记录为准；缺少 Chromium 时检查失败，不静默跳过。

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
