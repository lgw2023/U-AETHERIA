# ART-W04 · 工作装腰前合书 WP03 本地 Codex 任务

**日期：** 2026-11-27 · **Issue：** [#114](https://github.com/lgw2023/U-AETHERIA/issues/114)。本页定义接收交付与本机验收步骤，实际结果归[阶段报告](../../quality/qiguang-work-book-close-c03-r01-2026-11-27.md)。

## 可直接粘贴的简版

```text
请接手 U-AETHERIA Issue #114 的 WP03 腰前合书静态姿势验收。先读最新 AGENTS.md、CONTRIBUTING.md、本阶段 brief 与 MD/JSON；启动基线 main 为 eae9efb5b8f3adfd0dd43bcd0ec1bc3f9caf818c，交付前已整合 A12 #113 的 main 048091e3782b6f18d44f6795634546b73ef643ba，保留后续更新和既有验收成果。

从本轮交付包显式取得 W01、WP01、WP03 三张完整 PNG；以阶段记录及 SOURCE-INPUTS/FILE-MANIFEST 为准核 bytes/SHA、CRC、完整RGBA解码和3/3表格像素。工具运行、离线目视与本机网页分别记证。实际看15张离线板，重点为合拢书体、左手握脊、右手托底、短袖/腕饰/指尖遮挡和脚底；不要把静态端点往返记为连续合书动画。

既有 single 页面取证：WP03 静态10对，WP01→WP03→WP01四轮12对，W01→WP03→W01四轮12对，计划34对真实PNG/UI JSON及8次返回零差比较。补验导入、坏图保留、减少动态、真实重载和关页清理。失败批次保留并单列；发现阻断原画项则写明返修。

回写MD/JSON、brief、导航及Issue/PR，DCO提交后在最终干净head运行 git diff --check、public_guard.py 和 python3 scripts/local_checks.py。适用原画专项与四组通过、受测SHA与PR head一致后按既有授权合并并关闭#114。Actions保持关闭。回报原件/ZIP摘要、实际证据数、目视结论、8次恢复、生命周期、提交SHA与四组summary摘要。
```

## 1. 目标、基线与必读

接受工作装合书后的静态端点：头部 E02 正视，画面左手扶握书脊、右掌托底，同一小书合拢于腰前。原件与测量保持完整画布，便于后续合拢和下放补帧。

启动 `main` 为 `eae9efb5b8f3adfd0dd43bcd0ec1bc3f9caf818c`，tree 为 `d0167d8ce0148275ab63334847682cd1c8b80a00`，已含 WP02 #112。先核对远端最新 main 并保留后续成果。WP02 的 15 板、34 对网页与 8 次恢复是前序已通过证据，不重复计入 WP03。

必读：`AGENTS.md`、`CONTRIBUTING.md`、[本地门禁](../../delivery/ci-cd.md)、[WP03 brief](../qiguang-work-book-close-production-brief.md)、[本阶段 MD/JSON](../../quality/qiguang-work-book-close-c03-r01-2026-11-27.md)、[WP01 报告](../../quality/qiguang-work-book-c03-r01-2026-11-27.md)、[WP02 报告](../../quality/qiguang-work-reading-c03-r01-2026-11-27.md)、[Q 版规范](../chibi-design.md)、[美术质量标准](../asset-quality-standard.md)及[预览器说明](../../../spikes/avatar/art-preview/README.md)。

发布前已整合 A12 #113，交付基线为 `048091e3782b6f18d44f6795634546b73ef643ba`。包内说明保留制作启动基线，当前分支与本任务记录后续整合；原图及 ZIP 字节未改。

## 2. 接收与原件核验

使用当前登录账户可写的仓库外交付及证据目录。显式指定包根 `ART_W04_CLOSE_PACKAGE`、WP03 路径 `ART_W04_WP03_SOURCE` 和证据根 `ART_W04_CLOSE_EVIDENCE`，不得扫描整个磁盘寻找同名素材。

| 输入 | 文件名 | 固定来源 |
|---|---|---|
| W01 空手对照 | `qiguang-work-outfit-c03-e02-w01-raw.png` | 1,029,511 bytes；SHA-256 `050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb` |
| WP01 开书持书对照 | `qiguang-work-book-c03-wp01-hold-e02-raw.png` | 1,049,694 bytes；SHA-256 `0a3fd9c2e9f535fac397845efc3467afed63165fad4f68466703f3021039d3c7` |
| WP03 合书候选 | `qiguang-work-book-close-c03-wp03-closed-raw.png` | 1,022,614 bytes；SHA-256 `8fdd0fe2888ed951572f70214b1b83ddbbc43373c12575c4cb4b2d542ce0104c` |

核对 ZIP CRC、清单自身以外每件 bytes/SHA、三图 PNG 头与 Pillow 完整 `load()`、1086×1448／8-bit RGBA，并记录三图 alpha 极值与四边实际值。WP03 四边 alpha 应为零；W01／WP01 按已验收字节保留，不对旧原件追加新的透明边缘要求。原文件核验前后摘要相同。按 W01／WP01／WP03 的顺序重读 3258×1448 无标签表，3/3 格 RGBA 须等于对应原件。运行包内完整验包器：

```sh
python3 "$ART_W04_CLOSE_PACKAGE/tools/verify-package.py" "$ART_W04_CLOSE_PACKAGE"
```

已有合格离线产物可直接复核。若需复现，先复制到新的仓库外目录，按随包工具实参运行测量与出板；不要覆盖原交付后仍宣称 ZIP 字节不变：

```sh
python3 "$ART_W04_CLOSE_PACKAGE/tools/measure-inputs.py" "$ART_W04_CLOSE_PACKAGE"
node "$ART_W04_CLOSE_PACKAGE/tools/build-offline-proof.cjs" "$ART_W04_CLOSE_PACKAGE"
```

## 3. 离线板与目视项目

查看无标签三图表 1 张、两档四底 8 张、浅底参考线 2 张、眉眼浅深 2 张及手袖书浅深 2 张，共 15 张。眉眼源窗为 `[300,460,805,800]`；手袖书源窗为 `[250,780,850,1160]`。核对板图实测尺寸、来源顺序及固定裁窗，源图保持完整画布。

记录以下观察：

- WP03 与 W01/WP01 的脸型、E02 眉眼、短发、金星与腿带侧别一致；头顶、双靴及站位变化给出实测。
- 书体确实闭合为一组页块和两片封面，原金边、金脊可辨，尺寸能对应原来的开书；没有多一本书或新增装饰。
- 左手与书脊的接触、指尖遮边和右掌承重可读；短袖、前臂、腕饰与手掌连接连续，页块不穿过手指。
- 两档四底能分清空手、开书及闭书端点；浅深底的发梢、靴边和透明边缘按实际观察记录。

工具通过与目视通过分别登记。有阻断问题时保留候选、写清需要修改的区域，再交回美术修订。

## 4. 本机网页专项

沿用 `spikes/avatar/art-preview/index.html` 的 `single` 模式，不新增 runtime 映射或动作脚本。创建仓库外证据目录后捕获 WP03：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$ART_W04_WP03_SOURCE" \
  --output-dir "$ART_W04_CLOSE_EVIDENCE/wp03-static" \
  --layout single --with-guides
```

| 场景 | 计划真实 PNG/UI JSON |
|---|---:|
| WP03 两档四底及浅底参考线 | 10 对 |
| WP01→WP03→WP01，两档×浅深各一轮 | 12 对 |
| W01→WP03→W01，两档×浅深各一轮 | 12 对 |
| 合计 | 34 对 |

两档为 186×248／372×496 CSS px。记录实际 OS、浏览器、DPR、缩放及舞台整数外包围；原始截图不重采样。JSON 取自页面实际导出，保持全幅 source frame 和真实 null 字段。每档每底分轮下载，失败批次独立保留，不并入完整批次数量。

八次返回截图分别与同页同档旧端点逐像素比较，并确认中间 WP03 截图发生变化。实际观察书宽/书脊位置、手腕与袖口变化、头脚移动和深底轮廓。静态开闭切换不作为连续合书或取放书时序验收。

## 5. 生命周期与工程验收

检查单图导入、坏图失败后保留已确认图源和舞台像素、减少动态禁播、实际 reload 回空舞台、关页时对象 URL 与调度器清理。记录页面错误、外部请求、存活 URL、定时器、动画帧及运行动画的实际值。若采用受控可见性事件，明确属于模拟。

回写本阶段 MD/JSON、brief、导航、Issue/PR，保留旧结论。修复适用阻断项，DCO 提交后在最终干净 PR head 执行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 scripts/local_checks.py --output-parent "$ART_W04_CLOSE_EVIDENCE/checks"
```

完整四组必须绑定同一最终 SHA，记录运行前后工作树、`clean_commit`、四组退出码和 summary 摘要。原画专项、最终四组均通过，当前 PR head 与受测 SHA 一致后按既有授权转正合并，核对合并树并关闭 #114。GitHub Actions 保持关闭。工作装原生接入、物理 2×、iPhone 与新的 1800 秒常驻按各自专项安排。

## 6. 回报格式

回报启动 main、原画取证、最终受测及合并 SHA／tree；三张原图与 ZIP 的 bytes/SHA；清单、15 板和表格像素核验；真实网页与失败批次各自数量；书体、托手、遮挡及站位的具体观察；八次端点恢复；生命周期与错误数；四组 summary 摘要、Issue/PR 状态及下一张补帧目标。机器路径和私有素材只放仓库外证据，公开报告保留可核对的相对入口与摘要。
