# 角色素材独立预览器（v0.3）

一个可以直接打开的本地素材检查工具，用于查看项目正式角色图稿、表情板与动作帧。默认使用无角色的空白舞台；只有导入项目原始素材后才显示角色，避免自制占位图被误认为正式设计。工具与素材各自版本化，按[外观独立演进方式](../../../docs/art-direction/independent-evolution.md)持续迭代。

## 运行

直接在浏览器打开本目录的 `index.html`。运行页面无需构建、npm 安装或后端服务；也可在仓库根目录执行：

```sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory spikes/avatar/art-preview
```

然后访问 `http://127.0.0.1:8080`。页面不连接 Core、DSH 或应用 Renderer。

## 外观工作室原型（ART-W07）

独立入口为 [studio-preview.html](studio-preview.html)，或访问上述本地服务的 `/studio-preview.html`。基础装 R01 对应 [Issue #101](https://github.com/lgw2023/U-AETHERIA/issues/101) 和[R01 brief](../../../docs/art-direction/appearance-studio-production-brief.md)；工作装配置接入 R02 对应 [Issue #131](https://github.com/lgw2023/U-AETHERIA/issues/131)，见[R02 brief](../../../docs/art-direction/appearance-studio-work-closing-production-brief.md)及[本机验收任务](../../../docs/art-direction/prompts/appearance-studio-work-closing-local-codex-2026-11-28.md)。原 `index.html` 和 `pose-preview.html` 继续各自负责素材构图与分镜审阅。

页面默认空白。选择 ART-W06 准备器生成的完整样本目录（`sample.json`及`images/`内42张PNG），或在多文件入口同时选择清单和42张图。工具按已验收来源、SHA-256、字节数、PNG画布、43路映射和共享R02时序核对，全批解码成功后再更新预览。也可只导入已验收C03原件；该方式只开放全身E02静态，不开放未导入表情、半身或动作。合成包须在折叠状态面板显式允许，页面持续显示合成标记。

完整样本开放全身/半身各八表情及R02完整轮。舞台186×248 / 372×496 CSS px，浅深背景切换；全图等比包含，不裁透明区。完整轮复用`pose-preview-core.js`的27图、32段、8360ms；Stop、减少动态和隐藏回中性静止，恢复可见不自动重播。

工作装卡接收既有 `qiguang_work_sample.py` 生成的 `qiguang-work-closing-sample/v1` 目录，或同时选择 `sample.json` 与四张摘要命名 PNG。输入保持独立的 4 route / 4 PNG 格式；不能和基础装包混选，也不扩展旧 W06 的 43 route / 42 PNG 契约。四张原件仍为 1086×1448 RGBA8，保留全画布、原字节和登记摘要。准备样本时将下方两个变量设为仓库外的原件目录与新的输出目录：

```sh
python3 -B spikes/avatar/pet/qiguang_work_sample.py prepare \
  --asset-root "$WORK_STUDIO_ART" --output "$WORK_STUDIO_SAMPLE"
python3 -B spikes/avatar/pet/qiguang_work_sample.py verify "$WORK_STUDIO_SAMPLE/sample.json"
```

工作装实际提供 WP01 开书持书、WP04 窄 V 合拢、WP05 转书握脊、WP03 腰前闭书四个全身静态姿势。页面使用单独姿势控件，不提供此套未具备的半身或八表情。单次合书从共享 `work-close` 读取 240/240/180/540 ms；正常入选和 Stop 为 WP01，自然完成及活动分镜减少动态为 WP03，隐藏取消并保留当前姿势。减少动态下入选为 WP03，仍可手选四张静态原图；恢复显示或关闭减少动态都不续播。本页不增加暂停/恢复控件。

在工作装下选择“合书至空手”，导入十四姿势样本目录，或一次选入清单和 14 张 PNG。准备和核验命令见[R03 本机任务](../../../docs/art-direction/prompts/appearance-studio-work-close-putdown-local.md)。进入预览时显示空手 W01。点“播放一次”从 WP01 开始，经闭书、下放、撤托和下沿离场回到空手，全程 2820 ms。停止或播放中开启减少动态回 W01。静态时开启减少动态保留手选姿势，隐藏冻结当时的画面，恢复后保持静止。

基础装和两种工作装样本分别保存本页最新成功导入的配置，已导入后可以双向点选。点击未载入卡打开对应的本机目录选择入口，取消选择不改变当前预览或待确认操作。选择已加载配置会终止旧播放和待确认申请，保留已确认外观；新导入失败保留旧预览与配置。替换同类包时，旧包如仍被当前确认引用则继续持有，引用结束后释放。该列表只在当前页面存活，重载后重新导入。

“正在预览”与“当前使用（演示）”分别显示。主操作为“演示应用”；自动或手动演示均先收到首帧、再收到当前请求的确认。首帧本身不会更新当前使用，失败、取消与迟到回执保留旧确认。页面不写Core Binding。折叠面板的许可、缺失和不支持状态为故障场景演示，不是实际许可核准。

演示申请固定使用配置入口作为首帧：基础装 `full/E02`，合书 `work/WP01`，合书至空手 `work/W01`。手选 WP05、自然结束 WP03 或开启减少动态均不改写该申请首帧；当前预览仍可保持其实际姿势。回执须匹配申请代次、profile、候选来源和固定 route。此处没有更改角色身份、文字服务、会话或生产 Active Binding。

导出JSON记录实际来源摘要、`profileId`、入口与当前 route、sequence/controlPolicy、本页 `loadedProfiles`、显示形态、调度、请求代次与事件，省略图片字节、本机路径和Blob URL。静态时无持续RAF，已加载配置和已确认资源按引用持有；清空、真实重载或离开时全部释放。`window.AppearanceStudioReview.snapshot()`为只读取证入口，普通验收优先使用页面的真实JSON下载。

```sh
python3 -B spikes/avatar/art-preview/export-studio-reference.py --check
cd spikes/avatar/art-preview
npm test
AVATAR_PREVIEW_ARTIFACTS=<仓库外证据目录> npm run test:browser
```

`studio-reference.js`由现有C03索引及W06准备器生成，`workClosing` 字段由工作装准备器独立导出，均只含公开元数据；更新源登记后执行`export-studio-reference.py`再用`--check`核对。R03 还从十四源准备器导出 `workClosePutdown`。浏览器回归使用三种明确的合成包。R02 的检查包括四姿势/能力、双向切换、跨配置回执、在途导入、引用替换、四轮真实时钟合书、四相位控制及清理。系统减少动态使用媒体模拟，隐藏使用受控事件；四相位控制矩阵在页面 rAF 同一任务内投递合成 DOM 事件并记录 `isTrusted=false`，其他真实点选及四轮正常时钟实播分别留证。默认使用锁定Playwright的Chromium；已有浏览器可通过`AVATAR_PREVIEW_BROWSER_EXECUTABLE`指定（工作室专项另接受`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`），记录实际版本。测试代码就绪不代表浏览器已执行；原件页面、正常实播与最终四组按最终提交单独留证。基础装历史记录见[阶段报告](../../../docs/quality/appearance-studio-prototype-r01-2026-11-27.md)，本机步骤见[Codex任务](../../../docs/art-direction/prompts/appearance-studio-local-codex-2026-11-27.md)。

## 一次检查怎样进行

**ART-W04 单图衣装审阅：** [Issue #105](https://github.com/lgw2023/U-AETHERIA/issues/105) 使用下述单图入口，分别导入 C03 基础装与工作装 W01。每张沿用 `capture-review.cjs --layout single --with-guides`，两格并排板仅供离线查看，不能当作4×2表情表。W01 已通过全身 E02 静态原画审阅，详情见[制作 brief](../../../docs/art-direction/qiguang-work-outfit-production-brief.md)及[本地任务](../../../docs/art-direction/prompts/qiguang-work-outfit-local-codex-2026-11-27.md)。WP01/WP03/WP04/WP05 静态原画也已验收，[#126](https://github.com/lgw2023/U-AETHERIA/issues/126) 的四姿势合书时序使用下文 `pose-preview.html` 独立工作装组；W07 R02 将同一四源样本作为独立工作装配置导入，保留基础装及原有播放器的各自能力。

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

## 关键姿势分镜页（pose-0.8）

直接打开 [pose-preview.html](pose-preview.html)，或使用上文的本地服务后访问 `/pose-preview.html`。这是 ART-W03/ART-W04 的独立制作入口，保留 [#77 的六姿势 R01](https://github.com/lgw2023/U-AETHERIA/issues/77)，并提供书本过渡、[#83 接触补帧](https://github.com/lgw2023/U-AETHERIA/issues/83)、[#86 下沿出入](https://github.com/lgw2023/U-AETHERIA/issues/86)、[#89 整段节奏](https://github.com/lgw2023/U-AETHERIA/issues/89)、[#92 两处补帧 R02](https://github.com/lgw2023/U-AETHERIA/issues/92) 、[#126 工作装四姿势合书](https://github.com/lgw2023/U-AETHERIA/issues/126)、[#144 工作装放书 R01](https://github.com/lgw2023/U-AETHERIA/issues/144) 和 [#146 工作装合书至空手](https://github.com/lgw2023/U-AETHERIA/issues/146) 显式可选组。它将已绘制的全身 PNG 按计划时长离散切换，保留当前 `index.html` 的单图、八表情与 CSS 演示行为。

默认选择“关键姿势 R01”、舞台空白、无自动播放或重复。原六图和五段时间表无需任何新增素材即可继续使用。“书本过渡 R01”显示九图三条时间表；“书本接触 R01”显示十图两条局部时间表；“书本下沿出入 R01”显示十六图两条时间表；“书本整段节奏 R01”复用二十六张原图，提供完整取书、完整放书与整轮三条时间表，P03 仅作静态对照。“书本整段补帧 R02”增加 M01/M02 两个输入位置，原五组保持可用。“工作装四姿势合书时序 R01”只需四张 WP 原件，不依赖基础装 P00。换组取消旧分镜：旧六组回 P00，工作装合书组普通复位 WP01、减少动态已开时静态落 WP03，放书组和完整串接组均复位 W01；已确认素材、隐藏与减少动态标志保留。

页面不生成中间帧，不做交叉淡化、整图摇摆或缩放呼吸。书本组包含取书、放书及视线落页的静态补图；道具出入遮挡、眨眼和连续中间帧仍待制作。“进入/保持/退出”或具体段名表示切镜停留，不能当作完整连续动画。原六姿势以 C03 的 E02 平静脸为制作基准；本页不改画表情，也不接入 Core、生产 Binding 或原生播放器。

### 输入与静态检查

一次或分批选择本地 PNG。文件名用唯一的 `P00`–`P05`、`B01`–`B06`、`T01`–`T06`、`U01`–`U06`、`D01`–`D05`、`M01`–`M02` 或工作装 `W01`、`WP01`、`WP03`–`WP14` 片段，例如 `qiguang-P03-r01.png`；原始 `qiguang-master-c03-e02-raw.png` 直接识别为 P00，不必改名。W01 / WP ID 独立于基础装 ID，不通过改名塞入 P/B 槽；WP02 与 W02 等未用于本页的标签仍拒绝。每张最多 20 MiB，同一批次不能包含同一姿势的两个版本。已选择的整批文件均解码并计算 SHA-256 后才一起生效。每次非空选择先取消旧分镜，并立即使前一待载入批次失效，即使新选择的格式、命名或重复检查不通过；失败保留先前已确认素材和当时舞台，旧批次稍后完成也不能覆盖，导入完成后不自动播放。

| ID | 制作姿势 | 本轮用途 |
|---|---|---|
| P00 | C03 / E02 待机原件 | 站姿基准和 Stop 回退 |
| P01 | 轻回应 | 静态回应关键姿势 |
| P02 | 思考 | 静态思考关键姿势 |
| P03 | 工作翻页 | 手与书的操作姿势，不宣称已完成翻页动画 |
| P04 | 同书等待 | 保留 P03 的书和持物位置 |
| P05 | 空手休闲 | 静态放松姿势 |

制作画布基线为 **1086 × 1448 px**。工具完整 contain 原图，不裁透明区、不重定位、不重新导出图像。其他尺寸仍可检查，但清单会显示尺寸差异，导出 `matchesCanvas: false`；不能因此将统一画布验收标为通过。单独点选任一已载入姿势会取消旧分镜，并无限静态保持，播放调度器为零。

舞台为 186 × 248 / 372 × 496 CSS px；背景为浅、深、灰、棋盘格；参考线沿用原预览器。放大舞台仍不等于原生 backing scale 或物理 2× 屏。单图原画的两档四背景与参考线捕获继续使用下文 `capture-review.cjs --layout single --with-guides`。工作装时序的 16 对静态源证据通过本页真实点选/导出核对新组映射，单图入口证据不替代这项检查。

### 固定单次时间表

下列毫秒数是首轮分镜试播值，定义在 `pose-preview-core.js`。图像在相邻阶段边界硬切；退出段可能只保持同一张静态图。旧六组播放前须载入分镜使用的姿势及 P00；工作装组的独立依赖与回退见后文。

| 脚本 ID | 进入段 | 主姿势保持 | 退出段 | 总时长 / 自然终态 |
|---|---|---|---|---|
| `response` | P00 · 240 ms | P01 · 900 ms | P00 · 260 ms | 1400 ms / P00 |
| `thinking` | P00 · 240 ms | P02 · 1800 ms | P00 · 260 ms | 2300 ms / P00 |
| `work` | P04 · 300 ms | P03 · 1400 ms | P04 · 300 ms | 2000 ms / P04 |
| `wait` | P03 · 180 ms | P04 · 1800 ms | P04 · 220 ms | 2200 ms / P04 |
| `leisure` | P00 · 300 ms | P05 · 1600 ms | P00 · 300 ms | 2200 ms / P00 |

原组的工作从已持书的 P04 开始，等待结束也保留书。这五段时间表不改写为新补帧时序；需要检查补图时，明确选择下述书本过渡组。

### 书本过渡审阅组

`#poseReviewSet` 的 `book` 选项展示 P00、P03、P04 与 B01–B06 共九张。P00、P03、P04 保持已验收文件；P03 可与 B06 静态往返检查视线差异。B 编号只在此次书本补图阶段内使用，与历史背视候选 B02 无关。

| ID | 姿势 | 用途 |
|---|---|---|
| B01 | 空手低位伸手 | 取书前伸手 |
| B02 | 双手托住低位闭书 | 取书接住、放书降低共用 |
| B03 | 腰前半开书 | 打开、收拢共用 |
| B04 | 腰前闭书 | 抬起或合书保持 |
| B05 | 空手低位松手 | 放书后松手 |
| B06 | 工作翻页姿势、视线落页 | 对照 P03；原 P03 不替换 |

| 脚本 ID | 逐段姿势与配置时长（ms） | 总时长 | 自然终态 / 减少动态替代 |
|---|---|---:|---|
| `pickup` | P00 240 → B01 240 → B02 320 → B04 240 → B03 280 → P04 500 | 1820 | P04 / P04 |
| `putdown` | P04 300 → B03 240 → B04 300 → B02 320 → B05 240 → P00 300 | 1700 | P00 / P00 |
| `reading` | P04 300 → B06 1600 → P04 400 | 2300 | P04 / P04 |

以上为配置时长，实际帧调度时间以本机 UI 导出记录为准。取书与放书均为六段，结束索引为 6；落页为三段，结束索引为 3。B02/B03 复用相同原图，按方向排列。道具在空手与接书/松手之间的出现和离开仍以切镜表达，本轮不将其记为连续出入遮挡已经完成。

播放依实际分镜依赖启用，不要求九张全部齐全。`reading` 只需 P00、P04、B06；P00 始终为停止回退。界面列出当前分镜缺失 ID。可在任一组分批导入其他组素材；顶部计数和静态按钮只显示当前组，导出的 `sources` 保留所有已确认文件。换组保留文件，清除按钮则清除所有组的文件。

### 书本接触审阅组

`#poseReviewSet` 的 `contact` 选项使用 P00/B01/B02/B05 四张已验收基准及 T01–T06 六张接触补图，共十张。原 `keyposes` 六图/五脚本和 `book` 九图/三脚本的目录与时序保留，不自动改用新帧。

| ID | 制作姿势 |
|---|---|
| T01 | 接近留隙 |
| T02 | 首次触碰 |
| T03 | 握合遮边 |
| T04 | 双手下降 |
| T05 | 松开托手 |
| T06 | 末指离边 |

| 脚本 ID | 逐段姿势与配置时长（ms） | 总时长 | 自然终态 / 减少动态替代 |
|---|---|---:|---|
| `contact-receive` | B01 260 → T01 300 → T02 360 → T03 360 → B02 500 | 1780 | B02 / B02 |
| `contact-release` | B02 300 → T04 360 → T05 360 → T06 360 → B05 420 | 1800 | B05 / B05 |

每条片段为五段，最后一段完整停留后结束，完成索引为 5。自然终态分别持书 B02、空手 B05；Stop 仍回 P00。播放接书片段只需 P00/B01/B02/T01–T03，离手片段只需 P00/B02/B05/T04–T06，不要求另一半补图齐全。共享 B 图沿用同一缓存来源，替换一张后各组均使用最新确认文件；导入不自动换组。

本组审阅局部手书接触及松手次序。书体来源、最终离场与其后的回待机完整路径仍在后续制作范围；配置时间不是实际实播结果，也不证明连续动作已完成。

### 书本下沿出入审阅组

`#poseReviewSet` 的 `boundary` 选项包含 P00/B01/T01/T06/B05 五张已验收原件、U01–U06 六张入场图和 D01–D05 五张离场图，共十六张。旧三组、六份姿势/脚本目录及十条时间表保持不变；此组不自动接续或替换 contact 片段。

| 脚本 ID | 逐段姿势与配置时长（ms） | 总时长 | 自然终态 / 减少动态替代 |
|---|---|---:|---|
| `boundary-enter` | B01 260 → U01 100 → U02 100 → U03 100 → U04 100 → U05 100 → U06 120 → T01 360 | 1240 | T01 / T01 |
| `boundary-exit` | T06 240 → D01 100 → D02 100 → D03 100 → D04 100 → D05 120 → B05 360 | 1120 | B05 / B05 |

入场八段、离场七段，最后一段完整停留后完成索引分别为 8、7。U 帧采用阶段名 `boundary-in`，D 帧采用 `boundary-out`；同名阶段通过姿势 ID 和 `phaseIndex` 区分。小档实测入场 1255.8 ms、离场 1121.3 ms，大档 1253.1 / 1129.1 ms。[阶段报告](../../../docs/quality/qiguang-book-boundary-c03-r01-2026-11-26.md)记录阶段事件和切镜差异。

入场只需 P00/B01/T01/U01–U06，离场只需 P00/T06/B05/D01–D05；P00 同时是播放与 Stop 的必需图。仅缺另一方向素材不阻止当前片段。T01/T06 与 contact 组共享同一确认来源；导入、替换、换组和清空沿用通用规则。

书从固定源画布下沿 **y=1448** 出入；部分书体触底是原始图稿的明确内容，人物仍须完整。页面始终完整 contain 1086×1448 原图，不根据 alpha 边界重居中，不通过 CSS 裁切、平移或插值生成出入。每帧导出的 `currentSource.sourceRect` 应为完整真实源矩形；`footAnchor` 与 `safeArea` 继续作为人物构图参考，不是自动量测结果。书边的可见范围和人物实际脚底须在美术审阅中分别记录，不能把经过脚区的书计作靴底漂移。此舞台出入不声明真实桌面外部道具系统已接入。

### 书本整段节奏审阅组

`#poseReviewSet` 的 `cycle` 选项复用已验收的 P00/P03/P04、B01–B06、T01–T06、U01–U06 和 D01–D05 共二十六张原图，不引入新图稿。原四组及十二条时间表保持不变，新增组用于串看局部片段之间的接缝，再决定需要补画的位置。完整源画布、下沿 y=1448、既有原图和已经接受的局部差异继续保留。

| 脚本 ID | 逐段姿势与配置时长（ms） | 段数 / 总时长 | 自然终态 / 减少动态 |
|---|---|---|---|
| `cycle-pickup` | P00 240 → B01 260 → U01–U05 各 100 → U06 120 → T01 300 → T02 360 → T03 360 → B02 320 → B04 240 → B03 280 → P04 500 | 15 / 3480 ms | P04 / P04 |
| `cycle-putdown` | P04 300 → B03 240 → B04 300 → B02 320 → T04 360 → T05 360 → T06 240 → D01–D04 各 100 → D05 120 → B05 240 → P00 300 | 14 / 3180 ms | P00 / P00 |
| `cycle-full` | `cycle-pickup` 全部十五段 → B06 1600 → P04 400 → `cycle-putdown` 去掉首个 P04 段 | 30 / 8360 ms | P00 / P00 |

完整段从两条新子段及明确的阅读停留组成，不拼接旧片段的重复首尾保持。B01 使用 260 ms，T01 使用 300 ms，接书后的 B02 使用 320 ms，T06 使用下沿离场起段的 240 ms，B05 使用原回待机前的 240 ms。阅读前 P04 保留取书末尾的 500 ms，阅读后 P04 保持 400 ms，后面直接进入 B03 合书，不叠加另一个 P04 300 ms。末尾 P00 仍完整保持 300 ms 后才完成。

三条播放分别只需 **15、14、25** 张唯一原图（均含 P00）。P03 是朝前视线的静态对照，三条脚本都不使用它，缺少 P03 不禁播；取书无需 B06 或放书侧补图，放书无需 B06 或入场侧补图。完整段沿用 P04→B06→P04 的阅读关系，不为凑齐目录插入未设计的翻页/注视动作。

新增阶段名 `read` 表示 B06 低头阅读，`idle-return` 表示末尾 P00 回待机；其余沿用既有阶段名。重复出现的 B02/B03/B04/P04 及多个 U/D 图通过 `phaseIndex` 区分。完成索引为 15、14、30。播放、导入、暂停/取消、换组和清理继续使用同一实现；Stop 始终回 P00，选组或选脚本不自动播放。

本轮重点同台复核 P00→B01、U06→T01→T02、T03→B02→B04→B03→P04、P04→B06→P04、B02→T04→T05→T06、T06→D01、D04→D05→B05 和 B05→P00。小档实测取书 3481.3 ms、放书 3182.5 ms、完整轮 8365.3 ms，大档 3481.9 / 3181.7 / 8365.3 ms；[阶段报告](../../../docs/quality/qiguang-book-cycle-c03-r01-2026-11-26.md)记录逐段事件、接缝观察与下一轮补帧优先级，端点持时来源与方法见[整段制作说明](../../../docs/art-direction/qiguang-book-cycle-production-brief.md)。

### 两处补帧 R02 审阅准备

`#poseReviewSet` 的 `cycle-r02` 选项以原整段组二十六图目录加 M01/M02 组成二十八个输入位置。[#92](https://github.com/lgw2023/U-AETHERIA/issues/92) 依据 R01 本机观察，优先补 B05→P00 收手，再补 U06→T01 入掌跨步。2026-11-27 已接收并查看四参考，5次真实生成选M01第四稿与M02第一稿，四旧端点加两补帧作为六图增量交付；12板离线静态审阅已完成，两档原画实播已通过，最终工程回执见 PR #93。完整28图目录由本机已验收R01的26件原图与两补帧组合，P03仍可选。R02 的已验收配置和控制逻辑保留，页面不会为缺图生成占位角色。

| 新 ID | 制作要求 | 文件名与阶段标签 |
|---|---|---|
| M01 | 空手腕内旋、手指半收，位于 B05 外摊与 P00 垂手之间 | `qiguang-c03-cycle-r02-m01-half-return.png`；`hand-return` |
| M02 | 闭书从 U06 腰带前上移到 T01 掌下之间，保持接触前关系 | `qiguang-c03-cycle-r02-m02-palm-bridge.png`；`palm-bridge` |

原五组十五条脚本原值保留。R02 使用同一渲染器、来源缓存与调度器，在已验收总时长内分配两处持时；不修改旧原图、书体路径或脚底基准。

| 脚本 ID | 相对 R01 的变化 | 段数 / 总时长 | 不同依赖数 | 自然终态 / 减少动态 |
|---|---|---:|---:|---|
| `cycle-r02-pickup` | U06 120 不变，原 T01 300 分为 M02 120 → T01 180 | 16 / 3480 ms | 16 | P04 / P04 |
| `cycle-r02-putdown` | 原 B05 240 分为 B05 120 → M01 120，P00 300 不变 | 15 / 3180 ms | 15 | P00 / P00 |
| `cycle-r02-full` | R02 取书 → B06 1600 → P04 400 → R02 放书去首个 P04 | 32 / 8360 ms | 27 | P00 / P00 |

取书只新增 M02 依赖，放书只新增 M01 依赖，完整轮需要两张；P03 仍为选配静态对照，P00 仍是播放与 Stop 必需图。仅有旧原件时，旧整段组三条脚本继续启用，R02 明确提示相应缺图，不能用旧图改名充当补帧。旧六组共三十一个 ID，工作装合书增加四个，放书组另增加 W01 和 WP06–WP14 十个，WP03 共享同一原件，全局可识别四十五个；各组目录与依赖分别计算。

配置区间采用左闭右开：取书/完整轮 U06 `[1000,1120)`、M02 `[1120,1240)`、T01 `[1240,1420)`，T02 仍在 1420 ms 开始。完整轮 B05 `[7820,7940)`、M01 `[7940,8060)`、P00 `[8060,8360)`；独立放书对应 `[2640,2760)`、`[2760,2880)`、`[2880,3180)`。因此独立放书的 P00 切点是 **2880 ms**，2640 ms 是 B05 起点。两处新增切镜之外，阅读、回视与末段完成时刻保持。

R02 已按上述配置完成两档三段正常速度、两处接缝及末段回待机验收，事实见[阶段记录](../../../docs/quality/qiguang-book-cycle-c03-r02-2026-11-26.md)。后续修改需保存 R01/R02 的同台对照，不改写旧组已验收结论。

### 工作装四姿势合书时序 R01

`#poseReviewSet` 的 `work-closing` 选项服务 [Issue #126](https://github.com/lgw2023/U-AETHERIA/issues/126)，只含 WP01/WP04/WP05/WP03 四张已验收原件及一条 `work-close` 单次时间表。WP05 已随 [PR #125](https://github.com/lgw2023/U-AETHERIA/pull/125) 完成静态原画和最终门禁；本轮正常时钟原画实播及控制专项通过，最终门禁见 [PR #127](https://github.com/lgw2023/U-AETHERIA/pull/127)。范围见[时序 brief](../../../docs/art-direction/qiguang-work-book-closing-timing-brief.md)，实测状态见[阶段记录](../../../docs/quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md)。

| ID | 原文件名 | 本组作用 |
|---|---|---|
| WP01 | `qiguang-work-book-c03-wp01-hold-e02-raw.png` | 展开书起姿，固定 Stop/普通组复位 |
| WP04 | `qiguang-work-book-closing-c03-wp04-mid-raw.png` | 窄 V 合拢、开始换握 |
| WP05 | `qiguang-work-book-turn-c03-wp05-turn-raw.png` | 金脊左移、书体转向、下移握脊 |
| WP03 | `qiguang-work-book-close-c03-wp03-closed-raw.png` | 腰前闭书终态及活动分镜减少动态替代 |

| phaseIndex | phase / 姿势 | 区间（ms，左闭右开） | 持时 |
|---:|---|---|---:|
| 0 | `enter` / WP01 | `[0,240)` | 240 ms |
| 1 | `close` / WP04 | `[240,480)` | 240 ms |
| 2 | `turn-grip` / WP05 | `[480,660)` | 180 ms |
| 3 | `closed` / WP03 | `[660,1200)` | 540 ms |

总长 1200 ms；660 ms 进入闭书，540 ms 末段驻留完整消费后才 `completed`，完成索引为 4。自然结束保持 WP03，调度器归零，无自动循环。明确 Play 才从 WP01 开始下一轮；复位不是开书动画。本机实播保留这组节拍，原件以离散切镜呈现。

四张依赖缺一即禁播；P00、WP02 和 W01 不属于本脚本依赖。Stop 使用固定组复位点 WP01，与播放前手选了哪张图无关。选入工作装组通常回 WP01；用户或系统减少动态已经开启时，选组/脚本静态落 WP03。无活动分镜时切换减少动态保留当前手选图，Stop 后保持 WP01；关闭设置不自动播放。旧六组十八条时长与 P00 规则保持。

本机专项采用两档尺寸 × 浅/深底四条件：四原件各静态点选形成 **16 对 PNG/UI JSON**；每条件两轮正常时钟完整播放，共 **8 轮及 8 份完成 UI JSON**；三接缝每条件合记 **12 项观察**。视频或实时目视记录及真实相位事件按轮关联；控制和生命周期证据另列，不计入八轮或沿用旧 34 对矩阵。真实播放不手动推进时间、不在每个短相位强制截图。真实 rAF 跨过某中间姿势而没有显示时保留不足批次并重拍，不能只看终态判完整。执行步骤和控制矩阵见[本地任务](../../../docs/art-direction/prompts/qiguang-work-book-closing-timing-local-codex-2026-11-28.md)。

### 工作装放书时序 R01

`#poseReviewSet` 的 `work-putdown` 选项对应 [Issue #144](https://github.com/lgw2023/U-AETHERIA/issues/144)，只提供同名的一条 11 相位单次脚本。输入为 WP03、WP06–WP14、W01 的已验静态原件，原文件名、字节数、摘要和验收出处见[十一源登记](../../../docs/art-direction/qiguang-work-book-putdown-sources.json)。不改画原件，也不把已有合书片段接成长脚本；`work-closing` 的四源、240/240/180/540 ms、控制端点均保持原值。

| phaseIndex | phase / 姿势 | 计划区间（ms，左闭右开） | 持时 |
|---:|---|---|---:|
| 0 | `enter` / WP03 | `[0,240)` | 240 ms |
| 1 | `lower-hands` / WP06 | `[240,420)` | 180 ms |
| 2 | `open-hand` / WP07 | `[420,600)` | 180 ms |
| 3 | `last-touch` / WP08 | `[600,780)` | 180 ms |
| 4 | `lower` / WP09 | `[780,900)` | 120 ms |
| 5 | `lower` / WP10 | `[900,1020)` | 120 ms |
| 6 | `lower` / WP11 | `[1020,1140)` | 120 ms |
| 7 | `boundary-out` / WP12 | `[1140,1260)` | 120 ms |
| 8 | `boundary-out` / WP13 | `[1260,1380)` | 120 ms |
| 9 | `boundary-out` / WP14 | `[1380,1500)` | 120 ms |
| 10 | `idle-return` / W01 | `[1500,1860)` | 360 ms |

**原件正常速度与控制专项已通过，保留 1860 ms。** Play 从 WP03 起；1500 ms 显示 W01，消费末段 360 ms 后才在 1860 ms 完成，完成索引为 11，之后保持 W01。十一源缺一即禁播，不依赖 P00、WP01、WP04、WP05 或 WP02。WP03 在合书、放书两组之间复用同一已确认来源，替换该来源会在两组共同生效。

普通选组、Stop、活动分镜减少动态及自然终态均为 W01。单独选脚本准备在 WP03，明确 Play 才开始；减少动态已开时选脚本落 W01。暂停保留游标并允许明确恢复；改选、换组、导入、Stop、隐藏和减少动态均使旧游标失效。隐藏保留当时图，恢复可见或关闭减少动态不续播。无活动分镜时，减少动态保留当前手选原件，仍可静态点选十一图。

非空导入首先冻结取消时的姿势。首次选组后导入齐全显示 W01；播放中成功换图保持取消时的姿势并展示其最新确认版本，不自动回 W01 或重播。整批解码失败保留旧来源与像素。后发导入即使无效，也使前一未完成批次失效；清空、真实重载和真实关页分别核对来源释放与调度归零。

放书素材直接导入分镜页，不能把十一图写入旧 `qiguang-work-closing-sample/v1`。W06/W07 仍接收原有基础装 43 route / 42 PNG 和工作装合书 4 route / 4 PNG。两种样本的 `provenance.timing_source.sha256` 绑定整个 `pose-preview-core.js`：新增独立分镜也会改变该摘要。因此本次用实际 `export-studio-reference.py` 重导公开表；旧样本需在最终源码上由原准备器用**字节相同的已验 PNG**重新准备清单并验证。保留严格来源校验，不放宽旧清单接受条件；原 PNG、旧时序及公开样本 schema 均不改。

工具回归新增 W01/新 WP 命名、十一源缺件、各相位 Stop/改选、边界驻留、暂停恢复、用户/浏览器模拟减少动态、受控隐藏、跨八组切换、坏图/迟到导入以及清空/真实重载/关页。正常浏览器时钟的合成冒烟独立采样实际图像节点的十一种像素标记和相位事件。正式原件的两档浅深底、8 轮播放、接缝和控制证据按本机任务另记，不能由合成冒烟代替。

### 工作装合书至空手 R01

选择 `work-close-putdown`，一次导入合书与放书的十四张原件。两组共用的 WP03 只导入一次。普通选组显示 W01，点播放从 WP01 起，660 ms 进入腰前闭书，1200 ms 直接进入 WP06，2460 ms 回到空手，2820 ms 完成。Stop 和活动减少动态回到 W01，缺少任何必需姿势时页面列出其 ID 并禁播。[分镜与控制](../../../docs/art-direction/qiguang-work-close-putdown-brief.md) · [原件验收](../../../docs/quality/qiguang-work-close-putdown-r01-2026-11-29.md)

### 通用控制

| 控制 | 本页行为 |
|---|---|
| 暂停 / 恢复 | 暂停保留当前姿势和游标，清除调度器；明确恢复后从该游标继续。 |
| 改选姿势、脚本或审阅组 | 取消旧分镜；旧回调不能提交画面。选脚本不开始播放；换组保留文件，旧六组回 P00，工作装合书普通复位 WP01、减少动态已开时落 WP03；工作装放书统一回 W01。 |
| Stop | 当前组复位原件未载入时禁用；清除播放请求和暂停游标，旧六组固定回 P00，工作装合书固定回 WP01，工作装放书固定回 W01，不恢复任意播放前快照；改变背景、尺寸等不会重新播放。 |
| 隐藏 / 重新可见 | 隐藏时取消分镜，保留当时静态姿势；重新可见不自动续播。 |
| 用户 / 系统减少动态 | 取消 ready/playing/paused 的活动分镜；原组静态替代依次为 P01/P02/P04/P04/P05，书本组依次为 P04/P00/P04，接触组依次为 B02/B05，下沿组依次为 T01/B05，整段 R01/R02 两组均依次为 P04/P00/P00，工作装合书为 WP03，工作装放书为 W01。无活动分镜时保留当前静态图；关闭设置不自动续播，系统要求仍开启时不能播放。 |
| 自然结束 / 退出页面 | 结束后静态保持表中终态，无循环；退出清理调度器及本地 Blob URL。 |

此暂停游标用于审阅分镜，不改变原生 WorkshopPlayer 的既有停止、暂停或隐藏规则。

### 导出与实际页面取证

导出为 `kind: key-pose-animatic`、`previewVersion: pose-0.8` 的工作记录，保留 `schemaVersion=1` 及原有字段；新组沿用组回退与播放政策元数据：

- `reviewSet`：组 ID、名称、该组姿势、已载入姿势和脚本 ID，以及 `resetPose` / `reducedEntryPose`；工作装合书为 WP01/WP03，工作装放书为 W01/W01，旧组为 P00/P00。`requiredPoseIds` / `missingPoseIds` 是当前脚本依赖与缺图。
- `sources`：所有已确认姿势的原文件名、字节数、SHA-256、实际尺寸和画布匹配标记，包含暂未显示的另一组素材。
- `currentSource`：当前姿势的摘要与完整源矩形；`canvas`：CSS 尺寸、contain、背景及参考线。
- `script`：所选分镜的计划段落与固定 `resetPose`；`playback`：实际姿势、阶段、游标、控制状态、播放代次、可见性、减少动态、`resetPose` 和调度器状态。
- `playbackPolicy`：`resetPose`、`naturalFinalPose`、`reducedMotionFallback`、`stopUsesPlaybackSnapshot: false`、`hiddenBehavior: cancel-and-keep-current-pose`、`automaticResume: false`、`loop: false`。工作装合书前三项依次为 WP01/WP03/WP03，工作装放书三项均为 W01。
- `events`：最多最近 250 条初始、载入、阶段与控制记录，同时标明总数与丢弃数。每条事件包含 `reviewSet` 和 `phaseIndex`，换组事件 `review-set` 另记 `previousReviewSet`。`atMs` 为页面内单调时钟；`timelineElapsedMs` 到达计划终点时截断，`observedElapsedMs` 保留本页实际观测时间，不能用计划截断值替代实测时长。
- `environment`：浏览器 UA、DPR、页面协议。可选 `sourceCommit` 是取证者填写的 40 位 SHA，页面不会自行验证 Git，需外层证据清单另行绑定实际提交和源码摘要。

记录不包含图像、Blob URL 或绝对本机路径，`visualStatus` 始终为 `pending`。原图目视和阶段完成结论另行填写。不要把“存在一张可显示图”当作角色识别点或原画合格的自动判断。

没有新增时序捕获 CLI。实际原画的时序复核通过此页真实控件操作；本机需要批量留证时，可用仓库外一次性 Playwright 脚本完成静态截图、连续播放记录并点击“导出当前记录 JSON”，不能用构造的 JSON 替代 UI 输出。正常速度播放不以逐段暂停截图替代，也不强制每个短切点截图阻塞主线程。稳定控件为 `#poseReviewSet`（`keyposes` / `book` / `contact` / `boundary` / `cycle` / `cycle-r02` / `work-closing` / `work-putdown` / `work-close-putdown`）、`#poseFiles`、`button[data-pose]`、`#scriptSelect`、`#playSequence`、`#pauseSequence`、`#resumeSequence`、`#stopSequence`、`#poseReduceMotion`、`#poseGuides`、`#exportPoseReview`；舞台为 `#poseCanvas`，原图节点为 `#poseImage`。舞台数据属性包含 `data-pose`、`data-status`、`data-phase`、`data-run`、`data-review-set`、`data-scheduler-active`。

实际取证至少保存完整单次分镜，以及各阶段的改选和 Stop；书本组还需检查六段所有边界、P03 ↔ B06 静态差异；接触组检查五段局部次序、手书接触及自然终态与 Stop 的区别；下沿组检查八段/七段次序、书体经过底边、完整源矩形及 T01/T06 连接点。各组均需检查播放/暂停时换组；另验证暂停恢复、隐藏恢复、用户与系统减少动态。采用合成 `visibilitychange` 或浏览器媒体模拟时，明确标为模拟，不写成真实 OS 睡眠/显示器验收。截图保留整数外包围原尺寸，取证清单绑定源图和源码摘要。

### 开发验证

纯时序检查：

```sh
node --test spikes/avatar/art-preview/tests/pose-preview-core.test.cjs
```

安装过现有 Playwright / Chromium 后，在仓库根目录可执行新页面专项：

```sh
node --test spikes/avatar/art-preview/tests/pose-preview-browser.test.cjs
```

`npm test` 和 `npm run test:browser` 已同时纳入原入口与分镜入口测试，因此既有 `scripts/local_checks.py art-preview` 无需更改框架即可覆盖新增测试。合成 PNG 与可控时钟检查导入、切图、暂停/停止/隐藏/减少动态、批次竞态、导出及 Blob 清理；合成图的真实时钟冒烟另记实际耗时。这两类工具结果都不评价原画，原画正常速度与控制专项单列。设置 `AVATAR_PREVIEW_ARTIFACTS` 时，分镜测试写入其 `key-pose/` 子目录，避免覆盖原入口证据。

R02 的历史定义为原入口 6 项加分镜入口 14 项纯逻辑（共 20 项），以及原入口 10 组加分镜入口 17 组 Chromium 场景（共 27 组）。M01/M02 命名、16/15/27 方向依赖、R01 缺补图仍可播放、两处时间预算、三十二段完整消费和替换取消游标继续回归；R01 的 15/14/25 局部依赖、P03 选配、共享 P04 替换及旧下沿边界也保留。工作装专项新增四 WP 文件名、四图独立依赖、240/480/660/1200 ms 边界与末段完整驻留、固定 WP01 复位、WP03 静态替代和跨组控制。实际新增测试数与结果以当前提交报告为准，不沿用历史计数当作本轮执行结果。#78 的 20 ms 轮询修复保留，异步解码等待不依赖手动动画时钟；缺少 Chromium 时检查失败，不静默跳过。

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

工作进度见[ART-W08 交付计划](../../../docs/art-direction/delivery-plan.md)。栖光C03基础装、表情、跨形态和R02网页样片已有实际验收，作为[后续制作基线](../../../docs/art-direction/qiguang-c03-selection-review.md)；生产接入与其他角色美术决策由OD-041各子项记录，DeepSeek仍为默认主角。

## OD-041 制作资料索引核验

`verify-review-index.py` 用于 [Issue #94](https://github.com/lgw2023/U-AETHERIA/issues/94) 的资料归集。它核对[审阅索引](../../../docs/art-direction/qiguang-c03-review-index.json)与已有报告的文件名、字节数、SHA-256及分组，不加载原生资源或改变播放状态。

从仓库根运行默认来源检查及专用测试：

```sh
python3 -B spikes/avatar/art-preview/verify-review-index.py
python3 -B spikes/avatar/art-preview/tests/test_verify_review_index.py
```

默认检查51个语义对象、50个唯一摘要、9份来源JSON和162处字段绑定；原件检查明确为`not_run`。`master`/`expressions`/`turnaround`/`halfbody`/`keyposes`/`cycle-r02`等分组可共享同字节原件；背视`turnaround.B02`与书本`book.B02`始终分别识别。

核对当前账户已保存的R02目录时，显式传入含PNG的目录及一个新的仓库外回执文件：

```sh
python3 -B spikes/avatar/art-preview/verify-review-index.py \
  --group cycle-r02 --asset-root "$OD041_CYCLE" \
  --require-assets --output "$OD041_OUT/cycle-review.json"
```

支持重复`--asset-root`、重复`--group`和自定义`--index`。只读取给定根目录直接匹配的原文件名，不递归、不读符号链接、不修改原图；`--output`拒绝覆盖已有文件。多目录可使用已登记的字节相同别名，回执只写目录序号和文件名。

来源字段或文件摘要不匹配、同名不同字节冲突退出1；指定`--require-assets`后，必需缺件也退出1。参数/索引格式错误或输出无法新建退出2。未要求全量时允许部分盘点并如实列`missing`；R02的P03为可选，完整轮必需27项。文件核验不生成美术判断，实际对照按[本地任务](../../../docs/art-direction/prompts/qiguang-c03-selection-local-codex-2026-11-27.md)记录。

`art-preview`本地检查组先执行来源核验与8项Python工具专项，保存`avatar-art-review-index.json`，再执行原有Node逻辑和Chromium回归。该自动组不读取本机私有原画；本阶段显式目录核对与两档对照见[本机记录](../../../docs/quality/qiguang-c03-selection-2026-11-27.md)。
