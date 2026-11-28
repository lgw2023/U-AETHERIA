# ART-W07 外观工作室工作装合书接入 R02

**日期：2026-11-28 · 状态：本机工具、浏览器和原件专项已通过；最终 DCO 四组与合并回执见 [PR #133](https://github.com/lgw2023/U-AETHERIA/pull/133)。**

关联 [Issue #131](https://github.com/lgw2023/U-AETHERIA/issues/131)。启动主线为 `0bb4758bd27f46c6287a191699519fbe6220fb3b`，tree 为 `790a1f6eacea1f7442448f2100bdaaeb52dfcb9e`。入口是既有 [`studio-preview.html`](../../spikes/avatar/art-preview/studio-preview.html)，本机步骤见[完整任务与可复制短版](prompts/appearance-studio-work-closing-local-codex-2026-11-28.md)，实际结果归[阶段 MD](../quality/appearance-studio-work-closing-r02-2026-11-28.md) / [JSON](../quality/appearance-studio-work-closing-r02-2026-11-28.json)。

## 1. 目标与前序

工作室 R01 已由 [#101 / PR #103](https://github.com/lgw2023/U-AETHERIA/pull/103) 验收，提供 C03 单图、基础装完整样本、预览和两阶段演示应用。本轮让已导入的基础装与工作装在同页选择，工作装开放四张静态原件及一次合书；预览选择与“当前使用（演示）”继续分开。

[PR #129](https://github.com/lgw2023/U-AETHERIA/pull/129) 已合并，[Issue #128](https://github.com/lgw2023/U-AETHERIA/issues/128) 已 Completed。最终 DCO head `ab476951b3bca40db868e1462dfdac6ff83d07c6` 的受测树与实际合并树一致，原生 16 PNG / 4 JSON、两轮原件实播、控制清理及四组 `0/0/0/0` 已通过。四原件、网页合书与原生结论沿各自报告保留；工作室本轮的 PNG/UI JSON、实播和回执另取证。[原生记录](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.md) · [网页时序记录](../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md)

A14 [PR #121](https://github.com/lgw2023/U-AETHERIA/pull/121) 已合入基线；A15 [#130](https://github.com/lgw2023/U-AETHERIA/issues/130) 与 iOS [PR #124](https://github.com/lgw2023/U-AETHERIA/pull/124) 分别推进。生产 [Appearance Studio](../ui-ux/screens/avatar-appearance-studio.md) 与 [Binding](../specifications/outfit-and-presentation-binding.md) 仍按 Proposed 契约交接，本页不提交生产绑定、角色档案或安装状态。

## 2. 输入和能力

| 输入 | 校验与实际能力 | 演示应用首帧 |
|---|---|---|
| C03 单图 | 已登记 1086×1448 RGBA8；仅全身 E02 静态 | `full/E02` |
| 基础装完整样本 | `qiguang-native-sample/v1`，43 route / 42 PNG；全身/半身各八表情，R02 完整轮 27 图 / 32 段 / 8360 ms | `full/E02` |
| 工作装完整样本 | `qiguang-work-closing-sample/v1`，4 route / 4 PNG；WP01/WP04/WP05/WP03 四张全身静态，一次 `work-close` | `work/WP01` |

工作装输入直接复用 `qiguang-work-book-closing-timing-c03-r01-2026-11-28.zip`，**19,384,664 bytes**，SHA-256 **`08617f76af8b4ea0531e5f3b5887177121e854778a92d1d54a2d9a304a65ebbd`**。本轮不新增原画、不重打 ZIP，不改包内历史 `TIMING.json`。基础装复用已验收 W06 原件目录或按既有准备器重建。

| 工作姿势 | 登记原件 | bytes | SHA-256 |
|---|---|---:|---|
| WP01 | `qiguang-work-book-c03-wp01-hold-e02-raw.png` | 1049694 | `0a3fd9c2e9f535fac397845efc3467afed63165fad4f68466703f3021039d3c7` |
| WP04 | `qiguang-work-book-closing-c03-wp04-mid-raw.png` | 1043555 | `bd1380cf6267ad184ba9e83f1d43de60d0f7ccd50d05d84eb6b862b44389d61b` |
| WP05 | `qiguang-work-book-turn-c03-wp05-turn-raw.png` | 1043365 | `e4e50c18ce0dde100ad75c4c2cbefa19053de9fba4a2881536ff4574cb73f6be` |
| WP03 | `qiguang-work-book-close-c03-wp03-closed-raw.png` | 1022614 | `8fdd0fe2888ed951572f70214b1b83ddbbc43373c12575c4cb4b2d542ce0104c` |

四图均为完整 1086×1448 RGBA8，逐字节复制，不裁透明区、改锚点或重导出。C03 单图为 1,081,243 bytes，SHA-256 `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`；工作装单张图片不通过 C03 单图入口冒充已提供的整包能力。

## 3. 引用与兼容

[`qiguang_work_sample.py`](../../spikes/avatar/pet/qiguang_work_sample.py) 和既有 [`qiguang_sample.py`](../../spikes/avatar/pet/qiguang_sample.py) 分别负责样本准备/verify。浏览器按明确 schema 分派到 `profileId=c03` 或 `work-closing`，各自核对原件身份、路径、摘要、完整 PNG 解码、route 闭包、来源和时间表；基础装 43/42 校验保持，工作装严格 4/4。

[`export-studio-reference.py`](../../spikes/avatar/art-preview/export-studio-reference.py) 的 CLI 保持，生成的 `studio-reference.js` 增加 `workClosing` 引用；旧根对象继续承载 C03 引用。`--check` 同时检查两套来源，输出中的 `work_closing` 单列 4 route / 4 PNG / 4 段 / 1200 ms。工作装引用取已验准备器和[来源索引](qiguang-work-closing-review-index.json)，时序直接读取未修改的 `pose-preview-core.js`。

页面只保留两种衣装 profile 的当前导入；同 profile 新包全量校验成功后替换该项。旧确认仍引用的图源可以保留到确认被替换或清空，不能为凑“两个包”提前撤销当前使用。显式合成样本持续显示合成标识；实际原件、合成夹具和状态演示分别记证。

## 4. 页面操作与回执

衣装卡片显示已导入和待导入状态。已加载卡片切换预览，不自动应用；未导入卡片提供对应导入入口。基础装显示形态/表情和完整取放书；工作装显示四姿势和单次合书，不显示为半身、八表情或完整取放书。休闲装与 Live2D 继续标为未提供。

舞台保留 **186×248 / 372×496 CSS px** 和浅/深底，完整等比显示原画。工作装姿势顺序为 WP01 → WP04 → WP05 → WP03，配置持时 **240/240/180/540 ms**，总计 1200 ms。播放、正常入选和用户手选都只改变预览。

| 操作/状态 | 工作装行为 |
|---|---|
| 普通导入、选择已加载工作装卡片 | 预览 WP01；有效减少动态已开时以 WP03 静态进入 |
| 静态手选 | 四姿势均可选，取消旧片段并保持所选图；减少动态不禁止静态选择 |
| Play | 依赖完整时从 WP01 单次播放，完整消费 WP03 末段后保持 WP03 |
| Stop | 固定 WP01，取消旧调度 |
| 活动减少动态 | 取消并落 WP03；关闭后不自动续播 |
| 隐藏/恢复 | 取消并保留当时图；恢复可见不续播 |
| 已加载衣装切换或开始新导入 | 取消旧播放、待确认请求和应用计时器；此前确认的当前使用保留 |
| 导入失败 | 候选不提交，旧预览、已加载衣装和当前使用保留 |

基础装 R01 的中性回退、双形态八表情和 8360 ms 完整轮保持其已验行为。本页不新增暂停/恢复控件。

**演示应用首帧始终固定为 C03 全身 E02 或工作装 WP01。** 工作装预览因减少动态显示 WP03 时，Apply 仍冻结 WP01；手选 WP04/WP05 或切到基础装半身也不会改变本次应用首帧。请求绑定本次 profile、来源、首帧 route 和 generation；只有匹配请求的首帧与随后确认都到达，才更新“当前使用（演示）”。首帧成功、单次播放完成和切卡均不自行确认。

失败、取消、错误来源/代次及过期回执保留旧确认。两套衣装往返时核对旧确认仍可见，只有当前请求的确认能替换它。所有首帧/确认和许可受限等状态持续注明演示，不能写成真实 Core 或资源许可结论。

## 5. 生命周期

两种已加载衣装、正在预览、待确认和当前使用的引用分别核对。切换卡片保留另一已导入 profile；替换同 profile 时，旧确认使用的图源保留，失去所有引用的旧源及时释放。坏包或迟到导入创建的候选资源不得存活到清理之后。

清空、真实页面 reload 和重新导入后关页分别取证，核对 Blob URL、应用定时器、播放调度与待执行 rAF 归零。JSON 下载的临时 URL 另记释放。静态状态不持续刷新。证据使用真实页面导出，绑定来源摘要、预览/当前使用、请求、事件及资源计数；不包含原图字节、本机绝对路径或 Blob URL。

## 6. 原件专项计划与计数

| 类别 | 本轮计划 | 记录方法 |
|---|---:|---|
| 工作装静态 | **16 对真实 PNG/UI JSON** | 四姿势 × 两档 CSS 舞台 × 浅深底，逐张查看 |
| 两衣装双向往返 | **24 个阶段的 PNG/UI JSON 证据** | 每条件 C03 → 工作装 → C03 和工作装 → C03 → 工作装各一次，每方向起点/切入/返回三步 |
| 工作装正常时钟 | **4 轮 / 4 份完成 JSON** | 每档尺寸与背景组合一轮，四姿势实际显示，记录完成和 WP03 保持 |
| 基础装 R02 回归 | **至少 1 轮正常完整播放** | 实际 32 段 / 8360 ms 配置及终态，不使用工作装结果代替 |
| 跨衣装演示回执 | 按实际场景单列 | 固定首帧、两阶段确认、失败/取消、迟到与错来源、旧确认保留 |
| 控制与资源清理 | 按实际场景单列 | 两 profile 切换、替换/坏包/竞态、减少动态、隐藏、清空/reload/关页 |
| 布局与键盘 | 宽屏、390 px 窄视口分别记录 | 两卡、导入、姿势/形态、播放、应用、清空及导出可达，焦点清楚 |

往返的起点可引用同条件已实际采集的基线；切入、返回仍需实际点选和实际画面。按唯一文件统计新增 PNG/UI JSON，并列引用关系，不将复用基线重复算作新截图。普通偏好下往返使用 C03 全身 E02 与工作装 WP01，八次切入均应有可见变化，八次返回与各自起点逐像素比较；减少动态入选的 WP03 规则另测。

正常播放保持真实浏览器时钟，运行中不逐相位强制截图或推进虚拟时间。每轮四次实际姿势显示、完成事件、原图身份、真实时长和目视记录分别关联；故障轮、控制轮、基础装轮和合成轮不混入四轮原件合书。页面/系统减少动态和隐藏若使用模拟，明确标记；真实 reload / 关页使用实际生命周期事件。

## 7. 工程与完成条件

保留旧 W07 核心/浏览器回归，增加来源拒绝、跨 profile、固定 Apply 首帧、回执竞争与资源释放的针对性检查。原有 `index.html`、`pose-preview.html`、原生 W06 和 DeepSeek 入口保持；执行数字由实际输出登记，不沿用 #128 的计数。

完成本轮原件专项后，在最终干净 DCO head 运行完整 `python3 scripts/local_checks.py` 四组。阶段 MD/JSON 与 Issue/PR 记录实际 SHA/tree、平台、四组退出码、`clean_commit`、页面源码和输入摘要、原件/合成/模拟计数及未运行项。必需检查未通过时保持 Draft；通过后按已有授权核对 PR head 和实际合并树，合并并关闭 #131。

原图、准备出的私有包、PNG/UI JSON、视频和机器日志保存在仓库外。GitHub Actions 保持关闭，本轮不新增 1800 秒常驻。生产衣装 Binding、物理 2×、iPhone 与真实系统减少动态开关各自专项；既有原生验收和失败历史保留。
