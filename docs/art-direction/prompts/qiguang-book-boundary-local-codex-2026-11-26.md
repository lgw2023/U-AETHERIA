# 本地 Codex 阶段任务：栖光 C03 书本下沿出入 R01

**基线：** `main@4dd28ec601bede9627ae1b2d44e555b3e9c95696`，已包含 A7 及 PR #84。\
**分支：** `art/qiguang-book-boundary-20261126` · **Issue：** [#86](https://github.com/lgw2023/U-AETHERIA/issues/86)。\
**依据：** [制作 brief](../qiguang-book-boundary-production-brief.md)、[实际制作追溯](qiguang-book-boundary-imagegen-2026-11-26.md)、[阶段报告](../../quality/qiguang-book-boundary-c03-r01-2026-11-26.md)、[机器记录](../../quality/qiguang-book-boundary-c03-r01-2026-11-26.json)。

本机已完成原画专项和 23 组 Chromium，430 对原始证据及切镜差异见阶段报告。以下保留接手时的复验步骤。最终提交回执归 [PR #88](https://github.com/lgw2023/U-AETHERIA/pull/88)。

## 简版：可直接粘贴

请接手 U-AETHERIA #86「栖光 C03 书本下沿出入 R01」本机核验与收尾。先读最新 AGENTS、CONTRIBUTING、ci-cd 和本阶段 brief/报告，核对 main、PR head 与交付清单，保留 A7、DeepSeek 和 #83 全部已验收结果。仅导入 raw/ 十六件：P00/B01/T01/T06/B05 五原件＋U01–U06/D01–D05 十一新图。书从固定源 y=1448 下沿在腿靴前进出，不能裁紧/缩放归一化；旧全宽 alpha 不能当靴底，分别看左右外侧 ROI 与底行道具。

十六张最终原图、4×4 同尺度表及 **192 格两档离线实际目视已完成**，没有先行静态重画阻断；30 次生成/十一选稿已追溯。工具 `pose-0.4` 工作树 **16 项逻辑＋3 组源码 VM** 通过，**制作端未运行的 23 组浏览器已在本机通过**。请完成十六图两档四背景＋参考线的 **160 对静态计划**、boundary-enter **1240 ms 八段**与 boundary-exit **1120 ms 七段**正常速度实播、同台端点/遮挡、各阶段改选和 Stop、暂停/换组/隐藏/两种减少动态、部分/跨组/失败/快速导入与重载清理。终态/减少动态分别 T01、B05；播放与 Stop 都需要 P00，Stop 回 P00。旧三组十段继续复核。真实时长、PNG/UI JSON、源码/素材摘要及实际数分别记录。最后在干净最终 head 跑 `python3 scripts/local_checks.py` 四组；全部 0、clean_commit=true、SHA 一致且专项通过后更新文档、#86 和 PR，按已有授权合并。Actions 关闭，本轮不新增 30 分钟常驻。按下方完整版执行与回报，未执行项目不能写通过。

## 完整版

### 1. 核对基线和素材

阅读最新 `AGENTS.md`、`CONTRIBUTING.md`、`docs/delivery/ci-cd.md`、本阶段 brief/报告/JSON，以及 `docs/art-direction/{official-character,motion-library,chibi-design,asset-quality-standard}.md`、`spikes/avatar/art-preview/README.md`。核对远端 main、当前分支/PR head，安全保留整合后续更新。#61/#69/#73/#77/#81/#83 已完成；上一轮 T01 横移、T06 回撤和 +8 源 px 靴底差异、B04 第五稿下沉不重开返修。

在当前登录 macOS 会话自动验证。A7 已整合，保留 live route、授权/额度、迁移与原生聊天实现；本阶段不启用外部服务、不改生产 Asset/Presentation/Binding/IPC 或原生播放器。

十六原图、五原件字节保留、16/16 表格像素对应和 192 格技术/实际目视均已完成。U01/U05 旧稿仅作两件派生输入；其他弃稿不作最终素材。制作追溯为 30 调用、11 选稿，具体稿次见 brief。ZIP/FILE-MANIFEST 摘要以随交付的独立 `archive-verification` 记录与实际归档为准，归档后在阶段报告补入；接包时逐项核验。

解包目录使用 `QIGUANG_BOUNDARY_DELIVERY`，新证据根使用 `QIGUANG_BOUNDARY_REVIEW`，最终检查父目录使用 `QIGUANG_BOUNDARY_CHECKS`，均置仓库外。先核 ZIP CRC、FILE-MANIFEST 逐件 bytes/SHA-256、十六张 PNG 完整解码和透明通道。五原件按 brief 摘要逐字节核对，十一新图按实际产物清单核对。4×4 表应为 4344×5792、16/16 格与源 RGBA 相等。

只导入 `raw/` 的 **16 张最终单图**。`generation-inputs/` 的 U01/3、U05/1 两件仅供追溯，不属于最终帧；不把参考图、中间稿、192 格离线校样或 4×4 表导入充数。旧 keyposes/book/contact 的兼容检查另从已验收包补齐缺少原件，并核对旧摘要；不能用复制图凑数。

### 2. 两档静态捕获与实看

逐件调用既有入口。`QIGUANG_BOUNDARY_IMAGE` 指向清单中当前单图，`QIGUANG_BOUNDARY_FRAME_REVIEW` 指向新的或空目录；失败目录保留，重跑另建。

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$QIGUANG_BOUNDARY_IMAGE" \
  --output-dir "$QIGUANG_BOUNDARY_FRAME_REVIEW" --with-guides
```

计划 **128 组四背景＋32 组参考线＝160 对 PNG/UI JSON**；回报实际数。两档 CSS 舞台 186×248 / 372×496，记录 DPR、缩放、源矩形、CSS 边界、整数外包围和每件摘要。截图保持原始像素，不重采样为标签尺寸。

实际查看全部静态，先确认完整人物与 E02 识别点，再看书沿 y=1448 进出、书体可见面积、金边/书脊及腿靴前景遮挡。U01/D05 的边缘部分应与下沿相接，角色不得裁切；书不应在靴底突然消失、忽然缩小、淡出或穿过人物。入场沿 T01 书形/位置，离场沿 T06；目标书顶 y 仅作制作参考，不能直接抄成实测。

重点保留以下实际离线观察：U05/U06 外侧前襟灰蓝边块和金线变化；U05→U06 较小而 U06→T01 较大的书位变化；D04→D05 末尖中心左移 13.5 源 px、外侧靴底上回 8/10 源 px。两档离线无先行重画阻断，这些切镜观感需在正常时钟实播判断。

旧全宽 y=[1190,1340) 的 alpha 会被书污染。分别核对左靴外侧 ROI `[400,1250,475,1350)`、右侧 `[640,1250,720,1350)`，alpha≥128，记录 exclusive 可见底边；当前 audit 十六图均归属可见。相对 P00 最大左 +12/右 +13 源 px（两档最大约 2.23/4.45 文档 px），U06→T01 为 -5/-6，D04→D05 为 -8/-10；不和旧全宽口径混算，也不表示旧图改过。书遮挡该 ROI 时标明遮挡，不能据混合像素断言靴移位。另记底行 y=1447 道具像素/跨度并结合目视确认来源。所有测量只读，不调整原图或锚点。

### 3. 原画正常速度实播与同台对照

打开当前 PR 源码的 `pose-preview.html`，显式选择 `boundary`，用实际文件控件导入。当前实现 `previewVersion=pose-0.4`，`schemaVersion=1`、`kind` 与字段结构沿用；入场 enter / boundary-in×6 / hold，离场 enter / boundary-out×5 / exit，重复阶段按 `phaseIndex` 区分。包内副本是便携参考，正式证据绑定当前源码。使用真实页面时钟播放：

| 脚本 | 配置顺序（ms） | 合计 | 自然终态 / 减少动态 |
|---|---|---:|---|
| boundary-enter | B01 260 → U01 100 → U02 100 → U03 100 → U04 100 → U05 100 → U06 120 → T01 360 | 1240，8 段 | T01 / T01 |
| boundary-exit | T06 240 → D01 100 → D02 100 → D03 100 → D04 100 → D05 120 → B05 360 | 1120，7 段 | B05 / B05 |

两档各保存完整播放的阶段事件、原始 PNG、真实 UI 导出 JSON、配置与实际时长、终态和观察，含末段保持到自然完成。短段不靠截图用时改变播放速度；可另用静态点选核对每图，但不能把静态点选计为正常速度播放。

同一舞台前后点选全部十六图，观察逐步入画/出画和遮挡，尤其 B01→U01、U01→U02、U06→T01、T06→D01、D04→D05→B05。保存五原件同页同档基准；返回原件与该基准逐像素比较，不用另一页面或离线文档当基准。可衔接旧 contact 组确认端点，但不得改写旧十条时序。

### 4. 控制、依赖和清理

两档覆盖两条脚本的全部八/七阶段改选与 Stop，记录实际次数。Stop 回 P00；缺 P00 时播放和 Stop 都应禁用。入场只需 P00/B01/U01–U06/T01，离场只需 P00/T06/D01–D05/B05，缺当前段任一必需图禁播，不要求十六图全齐。

复核暂停保持游标/恢复余段，暂停后改选与换组取消旧游标；隐藏后再显示不续播；页面开关和 Chromium 媒体偏好分别触发减少动态到 T01/B05，解除仍静止。受控 visibilitychange 或媒体模拟要写实际方法，不记作物理平台测试。

验证全部已知 ID 可跨组导入且不自动换组；当前按钮/计数只列本组，导出来源保留全部已确认图。检查共享 T01/T06 替换、较晚批次优先、失败保留旧图、载入期间禁换组、清空所有组/Blob URL。原 keyposes/book/contact 三组十段以已验收原件复核到原定终态。

实际播放中重载，记录旧页 pagehide、调度停止与 URL 归零；新页默认空舞台、零来源，浏览器正常退出。真实 JSON 来自页面导出；记录事件范围和 dropped，截断时可拼合真实历史导出，不补造事件。页面错误、外部请求、原始 PNG/JSON 数和摘要都如实回报。

### 5. 工程门禁和回写

当前工作树 **16 项逻辑（6＋10）与 3 组源码 VM 已通过**，绑定 `boundary-code-review/result.json`，7,542 bytes，SHA-256 `25c0baca2876e5860c2669325548e7a46bb86316a369eea442483fb41f2f87ca`。六份当前源码和逻辑日志摘要已独立复核；旧六目录/三组、共用时序函数及页面渲染/调度/导入/清理均保持。VM 使用替代解码器和受控节点，不是浏览器、PNG 解码或原画运行证据，也不是最终 clean head 门禁。

**23 组 Chromium（原入口 10＋分镜 13）已在本机通过**，由本机执行并记录实际结果。检查数量随实际源码与输出回写，不用 #83 历史 15/21 代替本轮结果。已完成的离线 192 格、本机的网页原画、合成测试和原生门禁分别记证。最终干净 PR head 从仓库根运行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 scripts/local_checks.py --output-parent "$QIGUANG_BOUNDARY_CHECKS"
```

记录运行前后 SHA、clean_commit、contracts/synthetic/art-preview/native-workshop 四组退出码、平台/工具版本与 summary SHA-256。既有 native-workshop 执行，本轮不新增 30 分钟完整常驻。

回写本阶段 brief、质量 MD/JSON、导航、任务及 #86/对应 PR，保持旧验收报告。图像/PDF/ZIP、完整日志和个人路径留在仓库外，Git 仅公开规格、工具与脱敏证据。若新图阻断，列 ID/稿次/尺寸/背景和截图，交回重画，不用代码修造原画。

最终四组均 0、工作树干净、受测 SHA 与最终 head 相同且适用原画和工程审阅通过后，按既有授权合并并关闭 #86。提交按贡献规范带 DCO；main/head 改变则保留后续成果并按影响补验。Actions 保持关闭。

### 6. 回报格式

回报完整受测 head/合并 main；十六件 bytes/SHA、五原件不变、16 格源像素对应；离线与网页实际审阅数；十一帧真实书位、下沿相接、腿靴遮挡及左右 ROI 有效性；两段两档配置/实测时长和终态；全部控制/依赖/共享来源/清理结果；四组退出码、clean 状态、summary 与原画索引摘要；Issue/PR 状态、阻断项和下一交付。下沿画外通道是本轮分镜决定，不据此宣称主应用外部道具系统或全部连续物理动画已实现。
