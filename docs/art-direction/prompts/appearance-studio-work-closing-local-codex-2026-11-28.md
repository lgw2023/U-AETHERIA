# 外观工作室工作装合书 R02：本地 Codex 任务

日期：2026-11-28。关联 [Issue #131](https://github.com/lgw2023/U-AETHERIA/issues/131) 及本阶段 Draft PR。启动 main 为 `0bb4758bd27f46c6287a191699519fbe6220fb3b`，tree 为 `790a1f6eacea1f7442448f2100bdaaeb52dfcb9e`。本轮原件网页及最终 macOS 四组按[阶段记录](../../quality/appearance-studio-work-closing-r02-2026-11-28.md)登记，不能沿用前序通过状态。

## 可直接复制的短版

```text
继续 U-AETHERIA Issue #131“ART-W07 外观工作室工作装合书接入 R02”。读取当前 AGENTS.md、CONTRIBUTING.md、docs/delivery/ci-cd.md、新 brief、本任务、阶段 quality MD/JSON 和 art-preview/README。核对远端 main 与本任务 PR，保留其他工作树。启动 main 为 0bb4758bd27f46c6287a191699519fbe6220fb3b，tree790a1f6eacea1f7442448f2100bdaaeb52dfcb9e；PR129已合并、Issue128 Completed，原生四姿势与最终四组已验收。A14已完成，A15 #130 / iOS PR124沿各自范围推进。

本轮仅扩展既有 studio-preview.html：同页保留基础装与工作装两个已导入profile，卡片切换只改预览。保留C03单图、完整W06 43路42PNG、双形态八表情、R02完整轮；新增工作装4路4PNG、四全身姿势及1200ms单次合书。按明确schema分派，不能放宽旧包校验。reference.workClosing由既有export-studio-reference.py生成，--check同时核两套。

复用 qiguang-work-book-closing-timing-c03-r01-2026-11-28.zip：19384664bytes、SHA256 08617f76af8b4ea0531e5f3b5887177121e854778a92d1d54a2d9a304a65ebbd。用qiguang_work_sample.py prepare/verify准备四原件；C03用既有qiguang_sample.py或核验已接受样本。输入目录显式指定，样本及证据留仓库外，不重画、不改旧ZIP或旧质量失败历史。

工作装预览普通入选WP01，有效减少动态已开时入选WP03；四静态可选，Stop固定WP01，完整播放及活动减少动态WP03，隐藏取消保持、回来不续播。Apply演示首帧始终固定工作WP01/基础全身E02，与预览姿势及减少动态入选图分开。先首帧、后匹配当前来源/代次的确认，才改“当前使用（演示）”；失败、取消、切卡、替换与迟到回执保留旧确认。所有回执仍是演示，不写生产Binding。

真实原件计划：工作4姿势×186x248/372x496 CSS舞台×浅深底=16对PNG/UI JSON；每条件做C03→工作→C03和工作→C03→工作各一次，共24个三步阶段证据，8切入/8返回，返回逐像素比较。起点可引用已采同条件基线，只按实际唯一文件计数，不能把复用材料算新截图。工作每条件正常实播1轮，共4轮和4完成JSON；基础装R02另至少1轮完整正常实播。四姿势必须实际显示，记录真实事件/持时/完成与目视，不逐短相位截图阻塞时钟。

跨衣装固定首帧/确认、失败取消、过期或错误来源、同profile替换和并发导入、旧确认图源保留、减少动态/隐藏、清空/真实reload/再导入关页分别记证。宽1280x960与窄390x844浏览器视口核控件、键盘和焦点，记录实际DPR/缩放；窄屏不算iPhone，2倍CSS舞台不算物理2x。模拟系统偏好/visibility事件明确标注；真实生命周期另记。

先跑引用--check、全部npm逻辑与浏览器回归，再完成本轮原件专项。记录实际测试数、失败批次及页面错误/外部请求。最终在干净DCO head完整执行python3 scripts/local_checks.py四组，回写本阶段MD/JSON和Issue/PR。输入摘要、实际页面源码、受测SHA/tree和证据互相绑定。必需项全过后按授权核PR head、合并树并关闭131；未过保持Draft。GitHub Actions关闭，本轮不新增1800秒常驻。物理2x、iPhone、真实系统减少动态开关和生产衣装Binding继续专项。
```

## 1. 开始与输入

必读 [R02 brief](../appearance-studio-work-closing-production-brief.md)、[工作室 UI 记录](../../ui-ux/screens/avatar-appearance-studio.md)、[原生已验收报告](../../quality/qiguang-work-closing-native-c03-r01-2026-11-28.md)、[W07 R01 记录](../../quality/appearance-studio-prototype-r01-2026-11-27.md)及[工具说明](../../../spikes/avatar/art-preview/README.md)。使用当前 PR head 的独立干净检出，记录实际提交/tree、平台、Node、Python、浏览器、DPR、缩放和视口。

工作装使用旧时序 ZIP 的四个登记 raw 文件，包名、大小、SHA-256 和四原件完整信息见 brief。先核当前包 CRC/清单和当前四原件身份。包内 `pending` 与 `playback_executed=false` 保留交付时刻事实，不为本轮通过而重写。基础装输入及已接受差异继续使用原 C03/W06 来源。

在仓库根运行。`STUDIO_OUT` 为已存在、可写的仓库外绝对父目录；输出子目录均为新路径。`WORK_STUDIO_RAW` 指向旧工作装 ZIP 解压后的 `raw/`，只按登记 basename 读取显式目录。

```sh
python3 -B spikes/avatar/pet/qiguang_work_sample.py prepare \
  --asset-root "$WORK_STUDIO_RAW" --output "$STUDIO_OUT/work-sample"
python3 -B spikes/avatar/pet/qiguang_work_sample.py verify \
  "$STUDIO_OUT/work-sample/sample.json"
```

优先核验已接受的基础装样本。`C03_STUDIO_SAMPLE` 指向该样本目录：

```sh
python3 -B spikes/avatar/pet/qiguang_sample.py verify \
  "$C03_STUDIO_SAMPLE/sample.json"
```

需要重建基础装时，`C03_FULL`、`C03_HALF`、`C03_CYCLE` 分别指向已验全身八表情、半身八表情和 R02 原图目录；不要递归扫描宽泛素材根。

```sh
python3 -B spikes/avatar/pet/qiguang_sample.py prepare \
  --asset-root "$C03_FULL" --asset-root "$C03_HALF" \
  --asset-root "$C03_CYCLE" --output "$STUDIO_OUT/c03-sample"
python3 -B spikes/avatar/pet/qiguang_sample.py verify \
  "$STUDIO_OUT/c03-sample/sample.json"
```

两套分别核对 43 route / 42 PNG / 32 段 / 8360 ms 与 4 route / 4 PNG / 4 段 / 1200 ms。记录 `sample.json` 摘要及其真实 `source_commit`，并另外绑定本轮页面源码与受测提交。合成包用各准备器的 `prepare --synthetic --output <新目录>`，在页面显式允许且保留合成标识；不以合成包代替原件。

## 2. 工具回归与页面

```sh
python3 -B spikes/avatar/art-preview/export-studio-reference.py --check
python3 -B spikes/avatar/public_guard.py
git diff --check
```

`--check` 同时核 C03 和 `reference.workClosing`，旧 C03 根结构/43路42PNG保持，工作装输出在 `work_closing` 子摘要单列。生成引用通过导出器更新，不手改来源登记以迁就输入。

从 `spikes/avatar/art-preview` 执行：

```sh
npm ci --ignore-scripts --no-audit --no-fund
npm test
npx --no-install playwright install chromium
AVATAR_PREVIEW_ARTIFACTS="$STUDIO_OUT/browser" npm run test:browser
```

默认使用锁定 Playwright 的 Chromium；使用已有浏览器时显式设 `AVATAR_PREVIEW_BROWSER_EXECUTABLE`，工作室专项也接受 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`，记录实际版本。旧工作室核心与浏览器用例继续全跑；新增数量、通过/失败和真实时钟运行从输出取值。

直接打开本检出的 `spikes/avatar/art-preview/studio-preview.html`，或从仓库根启动 loopback 服务：

```sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory spikes/avatar/art-preview
```

访问 `http://127.0.0.1:8080/studio-preview.html`。默认空舞台，分别导入基础与工作样本后，在同页切换两卡。C03 单图入口仍只接收已登记 C03；工作装四图从完整目录/多文件样本入口进入。输入错误、未知 schema、错来源、少图/额外路由、坏图、不同 profile 冒充和合成未授权均应拒绝，原确认资源保留。

## 3. 原件静态与两衣装往返

每个条件先准备两套已加载原件，记录本页 profile、来源、当前使用与偏好。基础装以全身 E02 对照，普通工作装卡以 WP01 起姿；减少动态的特殊入选另列。

| CSS 舞台 | 背景 | 工作静态 | 双向往返 | 正常合书 |
|---|---|---:|---:|---:|
| 186×248 | 浅 | 4 对 | 6 个阶段 | 1 轮 + 完成 JSON |
| 186×248 | 深 | 4 对 | 6 个阶段 | 1 轮 + 完成 JSON |
| 372×496 | 浅 | 4 对 | 6 个阶段 | 1 轮 + 完成 JSON |
| 372×496 | 深 | 4 对 | 6 个阶段 | 1 轮 + 完成 JSON |

工作四姿势各实际点选、逐张观察，共 **16 对真实 PNG/UI JSON**。核书体展开/窄 V/转封面/闭合、左右指掌接触、短袖腕饰、头脚完整与边缘。图片完整等比显示，不裁透明区或重新居中；截图按实际整数外包围保存，不重采样。

每条件各做 **C03 → 工作装 → C03** 和 **工作装 → C03 → 工作装** 一次，合计 **24 个阶段的 PNG/UI JSON 证据**。八次切入应变化，八次返回与对应起点比较全舞台 RGBA 像素。允许引用同条件已经采集的起点基线；切入与返回必须实际操作并采集，不以复制旧文件作为返回结果。报告分别列计划阶段数、实际新增对数、复用索引与唯一文件数，不默认有 40 对不同文件。

每次 PNG 对应本页实际导出的审阅 JSON，记录可信操作/事件与姿势。优先使用“导出审阅记录”真实下载；只读 `window.AppearanceStudioReview.snapshot()` 可辅助核对，不能构造 JSON 代替页面结果。若用仓库外一次性浏览器脚本批量操作，保存脚本摘要及实际输入/输出，不新增虚构的捕获 CLI。

## 4. 正常时钟与回退

工作每条件一轮，共 **4 轮正常实播 / 4 份完成 JSON**。四姿势必须按 WP01 → WP04 → WP05 → WP03 实际显示，配置 **240/240/180/540 ms**，660 ms 进入闭书，1200 ms 后消费完末段并保持 WP03。记录真实事件、首末时间、各段实际出现及目视观察；不照抄原生 #129 的运行时间或容差。

运行中不逐相位强制截图、暂停时钟或用假时间推进。跳过某中间姿势、未完成或中断的轮次保留失败记录，修复后另取有效轮次。另用完整基础装至少正常播放一次 R02，核对 32 段 / 8360 ms 配置、自然终态 P00，以及 M01/M02 各 120 ms 等既有时序。

工作 Stop 固定 WP01，活动减少动态为 WP03；有效减少动态已开时新包/卡片入选静态 WP03，手选四图仍可用。隐藏取消并保持当时图，恢复不续播，明确 Play 才新起一轮。基础装继续原中性回退行为。控制轮不混入上述四轮。

## 5. 跨衣装演示应用、失败与资源清理

演示 Apply 固定首帧：基础装 **全身 E02**，工作装 **WP01**。先从工作 WP05 或减少动态入选的 WP03 发起 Apply，核对 pending 冻结 WP01；基础装从其他表情/半身发起时冻结全身 E02。预览当前图不应被误当成应用首帧。

在基础已确认、工作预览和反方向分别检查：开始请求后旧确认保持；首帧到达仍等待；匹配来源/profile/route/generation 的确认才更新。失败、取消、迟到/错请求/错来源、切卡和新导入使旧请求失效，不能替换旧确认。许可受限、缺失和不支持保持演示标识。

| 场景 | 核对点 |
|---|---|
| 两套已加载卡片往返 | 仅预览变化，另一 profile 原件保留，“当前使用（演示）”不随卡片切换 |
| 同 profile 成功替换 | 新包全量校验/解码后提交，旧播放和 pending 失效，旧确认仍可显示 |
| 错图、错摘要、缺图、坏 PNG | 失败候选撤销，旧预览、两套已加载资源和确认保留 |
| 后发/迟到导入 | 仅最新有效批次提交，迟到候选及其 URL 被清理 |
| 回执与引用交错 | 旧确认引用的包不被提前释放；新确认或清空后释放无引用旧源 |
| 清空 | 两套导入、预览、pending、确认一起清理，相关 URL、应用 timers、调度/rAF 归零 |
| 真正 reload | 实际重载回到空舞台，旧页面真实 pagehide/清理可追溯 |
| 重新导入后关闭 | 实际关页，剩余 URL、下载 URL、应用 timers 与播放调度清理完成 |

记录页面错误、外部请求和失败批次。系统减少动态、隐藏若由浏览器仿真或合成事件驱动，按实际方式标明；不要写成真实系统偏好切换。真实 reload 与关闭单列，不用手动分发事件替代。

## 6. 宽窄布局与键盘

在 **1280×960** 宽视口和 **390×844** 窄视口检查两卡、导入、姿势/表情、尺寸/背景、Play/Stop、Apply/取消、状态演示、清空和导出。记录实际 CSS 视口、DPR、浏览器缩放。工作装可用操作按四姿势能力呈现，半身和八表情不误显示为可用；基础装切回后恢复自身能力。

使用 Tab、Shift+Tab、方向键与 Enter/Space 核对可达性、选择和焦点。页面没有意外水平溢出；窄屏放大舞台允许已标明的局部滚动。只记录实际观察，浏览器窄视口不计 iPhone，2× CSS 舞台不计物理 2× 屏幕。

## 7. 最终工程与回报

最终从仓库根，在干净 DCO head 完整运行四组。`FINAL_CHECKS_PARENT` 为已存在、可写的仓库外父目录：

```sh
python3 scripts/local_checks.py --output-parent "$FINAL_CHECKS_PARENT"
```

原件浏览器专项与全套门禁串行安排，保留所有失败批次。记录 contracts / synthetic / art-preview / native-workshop 的实际退出码、受测 SHA/tree、`clean_commit`、平台和 summary SHA-256；源码变化后重新绑定最终取证。本轮沿用既有 native-workshop 门禁，不新增 1800 秒常驻，GitHub Actions 保持关闭。

公开结果写 `docs/quality/appearance-studio-work-closing-r02-2026-11-28.md` 与同名 JSON，回写 Issue #131 及 PR；原图、样本、截图、下载 JSON、视频、脚本和机器日志保存在仓库外。回报分列输入/代码绑定、16 静态对、24 往返阶段的实际与复用计数、四轮合书、基础完整轮、跨衣装回执、控制/清理、宽窄键盘、合成工具与最终四组。

全部适用项通过后按已有授权核对当前 PR head、合并树并关闭 #131；未运行或失败的必需项保持 Draft。PR #129 / Issue #128 及旧 W07 验收继续作为完成基线，生产 Binding、物理 2×、iPhone 与真实系统减少动态开关各自专项。
