# 工作装四姿势合书时序 R01：本地 Codex 任务

日期：2026-11-28。对应 [Issue #126](https://github.com/lgw2023/U-AETHERIA/issues/126) 中的本阶段 Draft PR。启动 main 为 `bb9e48cd9250c112f4145740990882128e7a1fd6`，tree 为 `5359a6ba2816118c8d3825cd863cacca98adaa0c`；WP05 的 PR #125 已合并，Issue #123 已 Completed。以下保留首轮验收任务。正常速度原画实播和控制结果见[阶段记录](../../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md)，最终门禁见 [PR #127](https://github.com/lgw2023/U-AETHERIA/pull/127)。

## 可直接复制的短版

```text
继续 U-AETHERIA Issue #126 的“ART-W04 工作装四姿势合书时序 R01”。先读取当前仓库 AGENTS.md、docs/art-direction/qiguang-work-book-closing-timing-brief.md、本任务全文、spikes/avatar/art-preview/README.md，以及本阶段 quality MD/JSON；核对 Issue #126 中本阶段 Draft PR 的最新 head。启动 main bb9e48cd9250c112f4145740990882128e7a1fd6 已包含合并的 PR #125，WP05 静态验收完成。保留 A14 PR #121 和 iOS PR #124 的并行工作，不改生产 Coordinator、Binding 或原生接入。

接收仓库外 qiguang-work-book-closing-timing-c03-r01-2026-11-28.zip。ZIP 字节数与 SHA-256 以 Issue #126 的包外登记值为准；先验 CRC、逐件清单、四原件大小/摘要/1086×1448 RGBA8 解码、四图表源格逐像素，再实际看完 15 板。不要重导出、裁紧、缩放或移动四原件。

在 pose-preview.html 的 work-closing 组导入 raw/ 中 WP01/WP04/WP05/WP03，仅用 work-close：240/240/180/540 ms，总 1200 ms，660 ms 进入 WP03，驻留结束才完成并保持。Stop/普通组复位固定 WP01，旧六组仍 P00；活动分镜减少动态用 WP03，关闭后不重播。暂停保留游标，显式恢复续播；隐藏取消、回来不续播。

分开记录工具合成测试与真实原画验收。两档 186×248 / 372×496 CSS px × 浅深底共四条件：四原件各静态点选，保存 16 对真实 PNG/UI JSON；每条件正常时钟完整播放两次，共 8 轮和 8 份真实完成 UI JSON，逐轮保存视频或实际目视记录及真实相位事件；三接缝每条件分别判断，共 12 项观察。不调用手动时间，不在每个短切点强制截图。真实 rAF 跨相位导致中间姿势没显示的轮次要保留不足记录并重拍，不能凭终态或计划数组算通过。

另做四阶段 Stop/改选、WP04/WP05 暂停恢复、播放与暂停跨组、用户/系统减少动态、隐藏恢复、显式重播、坏图失败保留、真实重载及再次导入后关页。Stop 返回须与 WP01 基线零像素差；源图与代码绑定到真实执行版本。合成可见性/媒体模拟明确标注。静态、完整轮、控制、失败批次分别计数；清理后 Blob URL、调度器、待执行 rAF 和运行动画归零，页面错误/外部请求为零。

执行适用逻辑/浏览器专项；在最终干净 DCO head 上完整运行 python3 scripts/local_checks.py，记录 macOS 实际平台、contracts/synthetic/art-preview/native-workshop 四组退出码、SHA/tree、clean_commit、证据和未运行项。源码改动后重跑最终门禁。GitHub Actions 保持关闭，不新增 1800 秒常驻。公开结果写 docs/quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md/json 并回写 Issue/PR；原件、板、视频和私有路径不进仓库。全部必需项通过后核对受测 SHA=PR head，按已有授权合并，再核对合并树并关闭 Issue #126；未通过保持 Draft。
```

## 1. 基线与输入

本任务验收的是已有四张原件的时序和控制。WP05 的 34 对静态证据、八次返回零差与四条顺序观察保留已完成结论，详见 [WP05 阶段记录](../../quality/qiguang-work-book-turn-c03-r01-2026-11-28.md)；本阶段不重复登记为新完成的静态工作。

读取 [brief](../qiguang-work-book-closing-timing-brief.md)、[动作库](../motion-library.md)、[工具说明](../../../spikes/avatar/art-preview/README.md)及 [AGENTS](../../../AGENTS.md)。当前实际 PR head 才是代码验收基线；启动 main 只用于识别接续关系。保留工作树既有改动，在独立干净检出运行最终检查。

ZIP 文件名为 `qiguang-work-book-closing-timing-c03-r01-2026-11-28.zip`。包外登记：`19384664` bytes，SHA-256 `08617f76af8b4ea0531e5f3b5887177121e854778a92d1d54a2d9a304a65ebbd`。若本任务随包分发，包内版本改为引用 Issue #126 的最终登记值，不嵌入该 ZIP 自身摘要。

| 原件 ID | `raw/` 下文件名 | bytes | SHA-256 |
|---|---|---:|---|
| WP01 | `qiguang-work-book-c03-wp01-hold-e02-raw.png` | 1049694 | `0a3fd9c2e9f535fac397845efc3467afed63165fad4f68466703f3021039d3c7` |
| WP04 | `qiguang-work-book-closing-c03-wp04-mid-raw.png` | 1043555 | `bd1380cf6267ad184ba9e83f1d43de60d0f7ccd50d05d84eb6b862b44389d61b` |
| WP05 | `qiguang-work-book-turn-c03-wp05-turn-raw.png` | 1043365 | `e4e50c18ce0dde100ad75c4c2cbefa19053de9fba4a2881536ff4574cb73f6be` |
| WP03 | `qiguang-work-book-close-c03-wp03-closed-raw.png` | 1022614 | `8fdd0fe2888ed951572f70214b1b83ddbbc43373c12575c4cb4b2d542ce0104c` |

核验 CRC、清单逐件摘要/大小、四原件完整解码为 1086×1448 RGBA8、源尺寸四图表各格逐 RGBA 像素相等，并实际查看 15 张离线板。板数为八张两档四底、两张浅底参考线、四张眉眼/手袖书细节、源尺寸四图一行一张。清单成员总数按实际包登记，不凭旧阶段数量推算。原件、解包目录与证据目录都在仓库外。

## 2. 启动工具与静态来源核对

在仓库根可直接打开 `spikes/avatar/art-preview/pose-preview.html`；需要本地服务时执行：

```sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory spikes/avatar/art-preview
```

访问 `http://127.0.0.1:8080/pose-preview.html`。页面无外部服务依赖。确认 `pose-0.7`，用 `#poseReviewSet` 选择 `work-closing`，用 `#poseFiles` 仅导入上述四原件。核对 `work-close` 和四张依赖；不需要基础装 P00，不把 WP 文件改名到 P/B 槽。

四条件为小档浅底、小档深底、大档浅底、大档深底。每条件静态点选四姿势，保存 **4 × 4 = 16 对**原始舞台 PNG 与点击“导出当前记录 JSON”所得文件。记录当前源文件名/摘要、完整 `sourceRect`、`matchesCanvas`、CSS 尺寸、实际整数外包围、DPR 和缩放。此时调度器应为零。保存各条件的 WP01 基线供 Stop 像素比较；不重采样截图，不将拼板或脚本构造的 JSON 当成页面导出。

## 3. 正常时钟播放与接缝

| 区间 | WP ID / phase | 持时 |
|---|---|---:|
| `[0,240)` ms | WP01 / `enter` | 240 ms |
| `[240,480)` ms | WP04 / `close` | 240 ms |
| `[480,660)` ms | WP05 / `turn-grip` | 180 ms |
| `[660,1200)` ms | WP03 / `closed` | 540 ms |

每条件两轮，共 **8 轮有效完整播放**。使用真实控件和浏览器正常时钟；运行期间不手动推进时间、不暂停抓帧、不强制每个短相位截图。每轮观察四姿势实际呈现、660 ms 后闭书驻留、1200 ms 后完成保持 WP03 和调度器归零。再点击真实导出，保存 **8 份完成 UI JSON**；视频或实时目视记录与真实相位事件按轮关联。

轻量记录真实 rAF 相位跨度。若某次回调跨过整个中间姿势，或视频/事件不足以确认其实际出现，该轮标为不足并保留，重拍有效轮次；同时报告总尝试数、有效数和失败/不足数。计划段落存在、手动时间模拟通过、最终画面是 WP03，都不能单独证明完整原画播放。

三接缝 × 四条件共 **12 项视觉结论**，每项使用同条件两轮，逐项回答：

1. WP01→WP04：展开 V 收窄是否清楚，书体和双手接续是否稳定。
2. WP04→WP05：金脊左移、封面转向和左指下移是否形成同一次换握，右掌是否持续承托。
3. WP05→WP03：末次封面转向与右掌调整是否突跳，闭书驻留是否稳定；同时看头顶/脚底有无可见抖动。

WP05 左掌已接近 WP03 高度，不预设它必须处于“严格一半”。全画布保留原件位置，不能通过舞台平移掩盖跳位。每轮记录计划 1200 ms 与真实 `observedElapsedMs`，检查完整事件没有被 250 条上限丢弃。若两轮视觉结果不同，保留具体差异，不能取平均写成通过。

## 4. 控制与生命周期

控制场景使用独立运行，不计入八轮完整播放。四阶段控制可由页面实际 `data-phase`/`phaseIndex` 触发真实按钮；某阶段未被真实呈现时应重试并记录，不能事后把控制事件归到未发生的阶段。

| 场景 | 操作 | 预期与证据 |
|---|---|---|
| 四阶段 Stop | 每个 phase 各一次，含 WP03 驻留尚未完成时 | 固定 WP01；清除请求/游标，返回像素等于相同条件基线；延后观察无旧回调覆盖 |
| 四阶段改选 | 每阶段点另一已载入静态姿势 | 新姿势稳定，旧序列取消，不自动续播 |
| WP04/WP05 暂停恢复 | 两姿势分别暂停、停留、明确恢复 | 静止时无调度，游标保留；恢复消费剩余时间并到 WP03 |
| 跨组 | 工作装播放与暂停时分别换旧组；再回工作装 | 旧组 P00、工作装 WP01；选组不播放、保留已确认来源；减少动态已开时进入工作装用 WP03 |
| 用户/系统减少动态 | playing、paused、ready 中启用；关闭后再观察 | 活动分镜回 WP03、无调度、不自动续播；系统要求未关则仍禁播；静态选择无活动分镜时保留所选图 |
| 隐藏/显式重播 | 播放时离开可见页，再回来；完成后明确点 Play | 隐藏取消并保留当时原件；回来不续播；明确 Play 从 WP01 重新单次播放 |
| 坏图/批次失效 | 先保留确认画面，再尝试坏 PNG/无效新批次 | 新导入取消旧序列；失败保留原来源和舞台，旧待解码批次不能反写 |
| 真重载与关页 | 有四原件时真重载；重新导入后关闭页面 | 重载回空台；各次退出释放已建图源及下载 Blob URL，调度器/rAF/运行动画归零 |

跨到旧组的原件可复用本机已验收 P00，单独登记其身份与加载来源；若只有合成 P00，该项明确记为工具功能检查，不混入四原件自然度结论。系统媒体模拟、合成 `visibilitychange` 和受控时钟场景均标注实际方式。分别记录控制尝试数/有效数、页面错误、外部请求、URL 创建/释放及剩余计数；不预设 URL 总数，因为 UI 下载也会创建 URL。

## 5. 自动检查和最终门禁

在具备既有依赖与 Chromium 的环境运行：

```sh
node --test spikes/avatar/art-preview/tests/pose-preview-core.test.cjs
node --test spikes/avatar/art-preview/tests/pose-preview-browser.test.cjs
```

工具检查应覆盖 WP 文件名唯一映射、四依赖、240/480/660/1200 ms 边界、末段持时完整消费、固定复位、减少动态、暂停恢复、旧六组回归与资源清理。实际测试数和退出码从运行记录抄录。合成 PNG/受控时钟与合成 PNG/真实时钟另列，均不记为真实原画自然度。

开发可先单跑相关组；最终在干净 DCO head 运行完整四组。`LOCAL_CHECK_EVIDENCE` 为已存在、可写的仓库外父目录：

```sh
python3 scripts/local_checks.py art-preview --output-parent "$LOCAL_CHECK_EVIDENCE"
python3 scripts/local_checks.py --output-parent "$LOCAL_CHECK_EVIDENCE"
```

记录 `contracts`、`synthetic`、`art-preview`、`native-workshop` 的真实退出码、平台、SHA/tree、`clean_commit`、`summary.json` 摘要。Mac 运行环境由当前会话实际状态决定；未运行或失败不得写通过。源码改变后重新取得最终干净提交证据，确认当前 PR head 与受测 SHA 一致。GitHub Actions 保持关闭，本轮不新增 1800 秒常驻。

## 6. 回报与完成

公开报告写入 `docs/quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md` 和同名 `.json`，回写 Issue #126 与其 Draft PR。原件、板、视频和原始网页回执在仓库外，公开记录仅用文件名、相对证据位置及摘要。

回报依次给出包与四原件核验、15 板实际查看、16 对静态来源、8 轮有效播放与所有失败批次、12 接缝结论、控制/生命周期、工具合成与真实时钟冒烟、最终 macOS 四组。注明实际受测 SHA/tree、平台、测试计数、证据摘要和剩余项。真实 UI 导出的 `visualStatus: pending` 保留原样，人工结论写外层报告，不改造原始 JSON。

本阶段通过表示正常速度四姿势合书样片与控制已验收。若接缝仍需补图，写具体位置并保持 Draft；不泛化为连续动画中间帧、原生工作装或 iPhone 已验收。全部本地必需项通过后，按既有授权核对 head、合并及合并树，再关闭 Issue #126；A14 与 iOS 的并行验收继续各自执行。
