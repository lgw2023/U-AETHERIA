# 本地 Codex 阶段任务：栖光 C03 书本过渡 R01

**启动 main：** `07d9b95edd3bd0a1bf1f4db6e5e65750bf34807d`（PR #78 已合并）。\
**分支：** `art/qiguang-book-transitions-20261126`。\
**Issue：** [#81](https://github.com/lgw2023/U-AETHERIA/issues/81)。\
**输入与实际状态：** [制作 brief](../qiguang-book-transitions-production-brief.md)、[阶段报告](../../quality/qiguang-book-transitions-c03-r01-2026-11-26.md)和[机器记录](../../quality/qiguang-book-transitions-c03-r01-2026-11-26.json)。

九图和两档 108 格离线校样已交付并实际目视，无阻断静态修订。15 次生成调用及所选六稿可查[完整生成提示词](qiguang-book-transitions-generation-2026-11-26.md)。14 项纯逻辑和 4 组实际源码函数 VM 复验通过，本机另完成 19 组 Chromium 回归与原画实播，结果见阶段报告，最终提交证据见 [PR #82](https://github.com/lgw2023/U-AETHERIA/pull/82)。

## 可直接粘贴的任务

请接手 U-AETHERIA 栖光 C03 书本过渡 R01 的本机核验与收尾。本轮九件输入为已验收 P00/P03/P04 原件和 B01–B06 六张增量：低位空手伸手、低位闭书接住/放下、腰前半开书、腰前闭书、低位空手松手、P03 落页视线。检查取书、收书和阅读三段离散时序，按实际结果更新本阶段 Issue/PR，满足最终门禁后按已有授权合并。#61、#69、#73、#77 保持 Completed，不把旧验收重开成待办。

### 1. 核对最新代码与输入

先读最新 `AGENTS.md`、`CONTRIBUTING.md`、`docs/delivery/ci-cd.md`、上述 brief/报告/JSON，以及 `docs/art-direction/{official-character,motion-library,chibi-design,asset-quality-standard}.md` 和 `spikes/avatar/art-preview/README.md`。核对远端 main、分支与 PR head，安全整合后续提交并保留本地工作，记录完整 SHA。当前 macOS 登录会话自动验证，Actions 保持关闭。

PNG、PDF、ZIP、参考图、原画截图和本机绝对路径保存在仓库外；公开源码仅回写规格、工具、摘要和脱敏结果。保留 DeepSeek、快捷聊天、A5/A6 与后续主线成果，不改生产 Asset/Presentation/Binding/IPC 或原生播放逻辑。更新 #81 及对应 PR，已有本阶段记录优先追加，不重复建单。

将解包目录设为 `QIGUANG_BOOK_DELIVERY`，新的外部证据根设为 `QIGUANG_BOOK_REVIEW`，最终门禁证据父目录设为 `QIGUANG_BOOK_CHECKS`。先核对 ZIP CRC、FILE-MANIFEST 的逐件 bytes/SHA-256、PNG 完整解码和 alpha。九图都应为 1086×1448 RGBA；三张 P 原件按 brief 中已验收摘要逐字节核验。B01–B06 按本阶段实算清单核验。不得将同名历史背视 B02 当作本阶段书本 B02；缺件直接列明，不复制占位。

书本组只导入本包 `raw/` 下的 **9 张最终图**。`generation-inputs/` 的 3 张保留中间稿仅用于来源追溯，不能一起导入或当作新验收帧。本包包含 P00/P03/P04 三原件；旧 P01/P02/P05 不在本包。复核原默认六图/五段时，从已验收的关键姿势 R01 包补入那三张原件并核对上一阶段摘要，不能用中间稿或复制图替代。

### 2. 九图静态网页取证与实看

每张原图调用现有捕获入口，输出目录为新的或空目录；失败目录保留，重跑另建。可逐件使用以下命令，将 `QIGUANG_BOOK_IMAGE` 指向清单中的当前单图、`QIGUANG_BOOK_FRAME_REVIEW` 指向该图的新证据子目录：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$QIGUANG_BOOK_IMAGE" \
  --output-dir "$QIGUANG_BOOK_FRAME_REVIEW" --with-guides
```

九图齐全时预期 **72 组四背景＋18 组参考线，共 90 PNG＋90 UI JSON**。此数为计划，回报实际数。核对源文件与每件截图/JSON 的摘要、源矩形、CSS 边界、整数外包围、关闭浏览器结果、页面错误和外部请求。保存 186×248 / 372×496 CSS 舞台的原始像素截图，不裁改为标签尺寸。

实际查看两档全部浅/深/灰/棋盘和参考线，记录：角色头脸/短发/星饰/衣装/双靴完整；书的闭合、半开、打开三态及手指接触可读；B01/B05 空手能区分；B06 相比 P03 的落页视线在小档是否成立。B06 是眼神落页，头部仍正面，不标成低头或独立眼层。B02/B04 位置不同必须符合从低位到腰前的动作意图，不按每张 alpha 包围盒重新居中来抹平位移。

重点保留并复核 B04 第 5 稿：alpha≥128 的头部带宽 808 源 px（P00 799），靴区下边界 1330（P00 1323），差 7 源 px，约小档 1.20 / 大档 2.40 CSS px。离线已登记该非零差异；请在 B02↔B04、P04↔B04 实际切换中判断是否有可见跳位，不能只凭静态结论写零漂移。衣装金线及局部生成差异按视觉连续性记录；只有 P00/P03/P04 三原件要求父图字节不变，六张补图不宣称像素复制。

### 3. 同舞台真实原画实播与控制

打开实际仓库的 `pose-preview.html`，用 `#poseReviewSet` 显式选择 `book` 书本审阅组，通过文件控件导入九张原图。原默认六姿势/五段为 `keyposes` 组，两组分别检查，不把包内旧页面副本替代当前 PR 源码。使用真实页面时钟播放：

| 分镜 | 姿势与配置 ms | 合计 | 终态 / 减少动态 |
|---|---|---:|---|
| pickup | P00 240 → B01 240 → B02 320 → B04 240 → B03 280 → P04 500 | 1820 | P04 / P04 |
| putdown | P04 300 → B03 240 → B04 300 → B02 320 → B05 240 → P00 300 | 1700 | P00 / P00 |
| reading | P04 300 → B06 1600 → P04 400 | 2300 | P04 / P04 |

两档分别保存完整分镜的实际事件、逐关键图 PNG、真实 UI JSON、逐段及总时长、终态和观察。额外做 P03↔B06、P04↔B03↔B04、P00↔B01↔B02↔B05↔P00 同台点选。实际时长和配置毫秒分列。B01→B02 的进入接触、B02→B05 的放下离手路径与遮挡是已登记的缺帧，不补造口袋、桌面或道具来源。书本出入、手指接触/遮挡和视线仍是离散关键图，未提供的中间帧不写成流畅完整动画。

覆盖以下控制：

1. 在每条片段的进入、主体和收尾改选或 Stop；暂停后改选、换组；旧游标与旧回调均不能复活。
2. 暂停保持当前图与剩余时间，明确恢复完成余段。Stop 在已载入 P00 时启用并回 P00；只导入 B 图而缺 P00 时应禁用，避免停止后切到缺图。换组和清空仍可以回到空白舞台。隐藏取消并保留当前静帧，再显示仍静止。
3. 页面减少动态开关与浏览器媒体偏好分别验证；静态替代按表，解除不续播。若用受控 visibilitychange 或媒体模拟，明确写执行方法和实际 visibilityState。
4. 快速/失败导入保留已确认资产，最新批次胜出；任一组均可导入全部已知 P/B ID，不自动换组。载入期间组选择器应禁用；换组回 P00（缺图则空白）并取消旧游标，已确认跨组资产保留。badge/静态按钮只列当前组，导出 sources 包含所有确认图。清空应清理所有组素材和 Blob URL。播放按分镜实际依赖启用，例如只有 P00/P04/B06 也应能播放 reading；缺任一必需图则不播放。
5. 原默认六图/五段入口保持可用；在另一组结束或中断后切回，原脚本与 P00/P04 不受新组污染。
6. 返回 P00/P04 时，与相同页面、背景、尺寸和设置的预存静态基准逐像素核对。P03 与 B06 的输入摘要不同，不要求二者逐像素相等。
7. 播放中实际重载/退出清理，保存调度器及 Blob URL 结果，浏览器正常退出；页面错误和外部请求按实报数。

可使用仓库外 Playwright 取证脚本驱动真实控件，并点击“导出当前记录 JSON”。不得构造未运行的 UI JSON。外层 manifest 绑定实际 Git SHA、工具源码与输入摘要；UI 的 sourceCommit 是人工输入，不视为页面已验证 Git。导出应为 schemaVersion=1、kind=key-pose-animatic、previewVersion=pose-0.2。核对 reviewSet 的 id/poseIds/loadedPoseIds/scriptIds、requiredPoseIds/missingPoseIds、sources/currentSource、完整 sourceRect、分镜段落、当前姿势/游标/状态、实际观测时长和 schedulerActive。每条 event 另带 reviewSet 与 phaseIndex；events 最多保留最近 250 条，dropped 非零时通过多次原始导出拼合并核对索引，或如实登记缺失。visualStatus=pending 由另行目视记录承接。

### 4. 工程验证、回写与完成条件

先按需运行工具纯测试与浏览器回归；保留 PR #78 已修复的独立导入轮询，不能再次用手动 RAF 驱动异步导入等待：

```sh
node --test spikes/avatar/art-preview/tests/core.test.cjs \
  spikes/avatar/art-preview/tests/pose-preview-core.test.cjs
node --test spikes/avatar/art-preview/tests/browser.test.cjs \
  spikes/avatar/art-preview/tests/pose-preview-browser.test.cjs
git diff --check
python3 -B spikes/avatar/public_guard.py
```

测试入口和文件以最新 README、package.json 为准。修复本阶段发现的阻断问题并补适用验证；工具测试使用合成图，不把它计为原画审阅。将实际美术结论、原图及证据摘要、环境、执行方式、时长、未验证项写回阶段 MD/JSON、brief、导航、Issue 与 PR。原生、物理 2×、iPhone 分别保留其范围；本轮不新增 30 分钟常驻，既有 native-workshop 门禁仍需执行。

文档与代码收尾后提交并带 DCO sign-off，在**干净的最终 PR head** 运行：

```sh
python3 scripts/local_checks.py --output-parent "$QIGUANG_BOOK_CHECKS"
```

contracts / synthetic / art-preview / native-workshop 四组全部退出 0、clean_commit=true，运行前后完整 SHA 与当前 PR head 相同，且原画专项与阻断审阅已完成后，按既有授权合并并关闭本阶段 Issue 为 Completed。若代码、文档或基线随后改变，重新核对最终 head 与必需证据；不要以先前提交的检查代替当前 head 门禁。

回报格式：最终受测 SHA → 合并 SHA；四组退出码、平台和 summary SHA；ZIP/清单/九图核验；静态及实播实际数量；逐姿势和三段观察；配置/实测时长；控制与退出清理；每个未完成补帧的具体位置；仓库报告、Issue/PR 与仓库外证据索引。不要只回“测试通过”。
