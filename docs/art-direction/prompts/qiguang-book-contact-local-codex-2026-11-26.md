# 本地 Codex 阶段任务：栖光 C03 接触中间图 R01

**启动 main：** `62f10bbf39891ada57ecf125e12895fff70bf865`（PR #82 已合并）。\
**分支：** `art/qiguang-book-contact-20261126`。\
**Issue：** [#83](https://github.com/lgw2023/U-AETHERIA/issues/83)。\
**输入与实际进度：** [制作 brief](../qiguang-book-contact-production-brief.md)、[阶段报告](../../quality/qiguang-book-contact-c03-r01-2026-11-26.md)、[机器记录](../../quality/qiguang-book-contact-c03-r01-2026-11-26.json)。

十张最终图已交付：13 次生成选出六张新图，四旧图字节保持；无标签 5×2 表的十格与源 RGBA 一致。两档 120 格离线校样均已技术核验并实际目视，没有进入本机前的静态重画阻断项。15 项纯逻辑及 2 组实际源码 VM 已通过；本机 21 组浏览器通过，100 对静态、197 对实播与控制证据已归入阶段报告。最终运行记录归 [PR #84](https://github.com/lgw2023/U-AETHERIA/pull/84)。下文保留复核步骤。[完整生成记录](qiguang-book-contact-generation-2026-11-26.md)

## 可直接粘贴的任务

请接手 U-AETHERIA 栖光 C03 接书与离手接触中间图 R01 的本机验收与收尾。输入为 P00/B01/B02/B05 四张已验收原件和 T01–T06 六张新增接触图，共十张 1086×1448 RGBA。检查接近→接触→握稳、下降→单手离开→最后指尖离开的局部分镜，按实际结果更新 #83 和对应 PR；完成最终门禁后按已有授权合并。#61/#69/#73/#77/#81 保持 Completed，上一轮 B04 第五稿与可见轻微下沉已验收，不重开返修。

### 1. 基线与输入

先读最新 `AGENTS.md`、`CONTRIBUTING.md`、`docs/delivery/ci-cd.md`，本阶段 brief/报告/JSON，以及 `docs/art-direction/{official-character,motion-library,chibi-design,asset-quality-standard}.md` 和 `spikes/avatar/art-preview/README.md`。核对远端 main、分支和 PR head，保留整合后续更新与本地工作，记录完整 SHA。使用当前登录 macOS 会话自动完成日常验证，Actions 保持关闭。DeepSeek、快捷聊天、A5/A6、并行 A7 与旧美术验收均保留；不改生产契约或原生播放实现。

解包目录使用任务变量 `QIGUANG_CONTACT_DELIVERY`，新证据根使用 `QIGUANG_CONTACT_REVIEW`，最终检查父目录使用 `QIGUANG_CONTACT_CHECKS`，均置于仓库外。先核对 ZIP CRC、FILE-MANIFEST 的逐件 bytes/SHA-256、PNG 完整解码和 alpha。四旧图按 brief 的已验收摘要核对，六新图按本次实算清单核对。十格表应为 5430×2896，5×2 各格与对应单图 RGBA 一致。

接触组只导入本包 `raw/` 的 **10 张最终图**；选稿为 T01/4、T02/3、T03/1、T04/1、T05/3、T06/1。`generation-inputs/` 的三张保留中间稿、参考输入和校样不属于验收素材。5×2 对照表也不能按 4×2 表情板导入。四旧图仅 P00/B01/B02/B05，其余旧 P/B 图不在本轮十件输入中。原 keyposes/book 组兼容复核须从各已验收包补入其余原件并核对旧摘要，不用复制图或中间稿凑数。书本 B02 与历史背视 B02 分清来源。

### 2. 十图实际网页捕获与目视

逐图使用现有命令。将 `QIGUANG_CONTACT_IMAGE` 设为当前原图，`QIGUANG_CONTACT_FRAME_REVIEW` 设为新的或空的证据子目录；失败目录保留，重跑另建。

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$QIGUANG_CONTACT_IMAGE" \
  --output-dir "$QIGUANG_CONTACT_FRAME_REVIEW" --with-guides
```

十图计划 **80 组四背景＋20 组参考线＝100 对 PNG/UI JSON**，回报实际数量。两档为 186×248 / 372×496 CSS px，记录 DPR、缩放、CSS 边界及整数外包围；截图保留原始像素，不重采样到标签尺寸。核对源图、截图和 JSON 的摘要、源矩形、格位与浏览器退出结果，记录页面错误/外部请求。

实际查看两档全部背景和参考线，重点记录：

1. T01 双手与完整闭书均有间隙；T02 首次碰到书底/书脊；T03 指节绕住书脊并遮住金边。三张不能仅靠标签区分。
2. T04 双手仍抓托并随书下降；T05 画面右托手离开、画面左手仍接触；T06 两手与仍可见的书已有明显空隙，是**已离手后回撤**。逐帧确认接触点与空隙，不能把 T06 写成将离未离的微小间隙帧。
3. 闭书体积、左右手分工、页块/金边/袖口遮挡连续；E02 脸、星饰侧别、衣装、双靴和脚底完整。新图的实际几何差异如实量化，不能写成像素继承或零漂移。
4. B01→T01 的书本来源、T06→B05 的完整离场尚未指定；这两处按缺项记录，不补造桌面/口袋，也不将本轮计为完整连续道具动画。

离线已登记 T01 完整书体偏画面左侧，T01→T02 有横移，T05→T06 的空隙扩大与手回撤在同舞台需再看。只读 alpha≥128 靴区下边界相对 P00 1323，T01–T06 分别 **+4/+6/+1/+2/+8/+8 源 px**；最大约 1.37/2.74 两档文档 px。本机按真实 CSS 边界观察这些差异，不能用逐张裁切/居中/缩放归一化，也不能从离线静态直接写无可见跳动。新图局部衣装线条及头部宽度并非像素复制。

### 3. 同舞台正常速度实播与控制

打开当前 PR 源码的 `pose-preview.html`，显式选择 `#poseReviewSet` 的 `contact` 组，通过实际文件控件导入十件。版本 `pose-0.3`，schemaVersion/kind 和原有导出字段保持不变。包内页面副本仅供便携复核，正式证据绑定当前源码。用真实页面时钟分别播放两条分镜：

| 脚本 | 配置顺序（ms） | 合计 | 正常终态 / 减少动态 |
|---|---|---:|---|
| contact-receive | B01 260 → T01 300 → T02 360 → T03 360 → B02 500 | 1780 | B02 / B02 |
| contact-release | B02 300 → T04 360 → T05 360 → T06 360 → B05 420 | 1800 | B05 / B05 |

两档各保存逐阶段原始 PNG、真实 UI 导出 JSON、事件与实际时长、终态。配置与实测分列；另外同台前后点选全部接触图，观察金边遮挡、间隙和站立位置。保存 P00/B01/B02/B05 同页面基准，返回相同原件时与该页面同设置基准逐像素比较；不能用离线图或另一页面当基准。

覆盖每段的前、中、后改选和 Stop、暂停与恢复、暂停后改选/换组、隐藏后显示、页面与 Chromium 媒体两种减少动态、快速/失败导入、按实际片段依赖部分导入、跨组载入、旧组兼容和 pagehide 清理。Stop 需要 P00 并回 P00；无 P00 时禁用，换组/清空仍可空舞台。receive 只需 P00/B01/T01/T02/T03/B02，release 只需 P00/B02/T04/T05/T06/B05；缺本段任何必需图则禁播，不要求十件全齐。

导入全部已知 P/B/T ID 不自动换组，当前组按钮/计数只列本组，已确认跨组来源仍保留。换组取消播放与暂停游标；载入期间组选择器禁用；失败保留上一批已确认图；清空应释放所有组素材。实际重载后记录旧页调度停止及 Blob URL 归零，正常退出浏览器。

真实 UI JSON 必须来自页面导出，不用测试内部对象伪装。记录事件范围与 dropped 数；窗口截断可拼合真实历史导出但不得补造事件。受控 visibilitychange、媒体模拟、固定动画时钟的合成测试与正常速度原画实播分开记证。

### 4. 工程检查与回写

针对修订先跑必要检查，再在最终干净 PR head 运行以下命令，证据保留在仓库外：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 scripts/local_checks.py --output-parent "$QIGUANG_CONTACT_CHECKS"
```

必须记录 contracts、synthetic、art-preview、native-workshop 的实际退出码、运行前后 SHA、`clean_commit`、平台/工具版本和 summary SHA-256。新的纯逻辑/浏览器数量按当前输出回报，不沿用 #81 的 14/19 作为本轮新结果。合成输入通过、源码函数复验、离线 120 格、真实原画网页和原生结果分别记证。本轮未改原生常驻逻辑，不新增 30 分钟驻留；既有 native-workshop 门禁照常执行。

只回写本阶段 brief、报告/JSON、导航、本地任务、#83 与对应 PR。图片/PDF/ZIP、个人路径、完整截图日志保存在仓库外；公开记录用脱敏证据索引与摘要。若发现阻断图稿问题，列具体 T 帧、背景/尺寸与证据交回重画，不通过程序修造原图。

四组均为 0、`clean_commit=true`、受测 SHA 与最终 head 相同，适用原画审阅及审查完成后，按既有授权合并并关闭 #83。每次提交按贡献规范带 DCO；main 或 PR head 改变时核对后续成果并按实际影响补验。Actions 保持关闭，不等待托管检查。

### 5. 回报格式

请回报：最终受测 head、合并后 main 与祖先关系；十件 bytes/SHA-256、四旧图字节保持与十格像素核对；实际静态/实播 PNG 和 UI JSON 数及证据摘要；六张接触图逐张观察与两段配置/实测时长；各控制、跨组、返回端点、事件丢弃和退出清理结果；四组门禁退出码/clean 状态/summary 摘要；Issue/PR 状态、实际返修项和下一交付。保留尚未定义的来源/完整离场，不将其与已完成局部接触混记。
