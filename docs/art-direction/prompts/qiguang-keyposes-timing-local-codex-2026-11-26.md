# 本地 Codex 阶段任务：栖光 C03 关键姿势与切换时序

**Issue：** [#77](https://github.com/lgw2023/U-AETHERIA/issues/77) · **分支：** `art/qiguang-keyposes-timing-20261126`。
**启动 main：** `565b551d141a31b92dee28e27f73ae200455311d`（PR #74 已合并）。
**输入与状态入口：** [本阶段 brief](../qiguang-keyposes-timing-production-brief.md)及[阶段报告](../../quality/qiguang-keyposes-timing-c03-r01-2026-11-26.md)。六张原图和无标签 3 × 2 对照表已交付，两档 72 格离线目视完成；本任务的本机执行结果见阶段报告，最终工程证据见 [PR #78](https://github.com/lgw2023/U-AETHERIA/pull/78)。

## 可直接粘贴的任务

请接手 U-AETHERIA 栖光 C03 关键姿势 R01 的本机素材核验、真实网页审阅和工程收尾。#61、#69、#73 已完成，不重开；本阶段更新 #77 及对应 PR。交付范围是 P00–P05 六张 E02 全身关键姿势、同尺度对照及独立 animatic 时序草样。P00 是 C03 原件；P01 右手轻回应、P02 同手轻触下巴外缘、P03 正视持书翻页关键姿势、P04 同书同位等待、P05 空手放松。完成下面的实际验证再回写和合并。

### 1. 核对主线、文档与交付

先核对最新 `main`、当前分支、#77 和 PR，记录完整 SHA，安全整合后续更新并保留本地工作。读取最新 `AGENTS.md`、`CONTRIBUTING.md`、`docs/delivery/ci-cd.md`，以及：

- `docs/art-direction/qiguang-keyposes-timing-production-brief.md`
- `docs/art-direction/official-character.md`、`motion-library.md`、`chibi-design.md`、`asset-quality-standard.md`
- `docs/quality/qiguang-expressions-c03-r01-2026-11-25.md` 与同名 JSON
- `docs/quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md` 与同名 JSON
- `spikes/avatar/art-preview/README.md` 的静态捕获与独立姿势时序章节

继续使用当前 macOS 登录账户自动运行，GitHub Actions 保持关闭。PNG、ZIP、PDF、参考图和含角色截图保存在仓库外；仓库回写源码、规格、摘要及脱敏证据。保留 DeepSeek 已验收行为、A5 与其他主线成果。

将本阶段交付目录设为 `QIGUANG_POSE_DELIVERY`，新的仓库外网页证据根设为 `QIGUANG_POSE_REVIEW`，最终门禁证据父目录设为 `QIGUANG_POSE_CHECKS`。按实际交付清单核对 ZIP CRC、逐件字节数/SHA-256、解码尺寸与 alpha；缺件如实列明，不复制 P00 或生成占位图补齐。

六张输入均应为 1086 × 1448 RGBA，文件名为 `raw/qiguang-c03-keyposes-r01-p00-idle-e02.png`、`p01-respond-e02.png`、`p02-think-e02.png`、`p03-work-e02.png`、`p04-wait-e02.png`、`p05-relax-e02.png`，后五张使用相同 `qiguang-c03-keyposes-r01-` 前缀。P00 必须与 C03 字节相同，1,081,243 bytes、SHA-256 `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`。其他摘要按本阶段报告/JSON 核验。五张新图只在视觉上沿用 E02，未逐像素继承脸部；源图保持原始 alpha，无后处理/归一化。六格表为 3 × 2 审阅图，不能按旧 4 × 2 表情格式导入；新时序入口加载六单图。

### 2. 静态原画逐图取证与目视

从仓库根执行；各输出子目录须为新的或空目录，失败目录保留，重跑使用新目录：

```sh
mkdir -p "$QIGUANG_POSE_REVIEW"
for pose in p00-idle p01-respond p02-think p03-work p04-wait p05-relax; do
  node spikes/avatar/art-preview/capture-review.cjs \
    --image "$QIGUANG_POSE_DELIVERY/raw/qiguang-c03-keyposes-r01-${pose}-e02.png" \
    --output-dir "$QIGUANG_POSE_REVIEW/$pose" --with-guides || exit 1
done
```

六张齐全时预期每张 8 组四背景 + 2 组参考线，总计 60 张 PNG 和 60 份 UI JSON。核对实际数量、输入/输出摘要、源尺寸、`browser_closed`、页面错误和外部请求；`status=complete` 仅为捕获完成。保留整数外包围的原始截图，不裁改为 186 × 248 / 372 × 496 标签尺寸。

在两档 CSS 舞台实际查看浅/深/灰/棋盘背景。逐张记录 E02 脸、短发与星饰侧别、衣装、手指和披肩遮挡、双靴/脚底、透明边缘及同尺度位置。P01 右手在正面画面左侧；P02 同手接触下巴外缘；P03/P04 必须是同一本无字深色书且位置和尺度连续。P03 的 E02 正视应按本轮交付审阅，低头看书与视线落页仍待制作。小档先看动作可读性，放大档补查细节，不只看命名图板。

### 3. 独立时序页面的真实原画复核

打开 `spikes/avatar/art-preview/pose-preview.html`，通过真实文件控件导入六张 PNG。该入口按文件名中的 P00–P05 识别姿势；保留原图画布与位置。现有 `index.html` 仍用于静态捕获和原有 CSS 演示，不把其整图移动视为本阶段的多图动作。

按最新 README 与实际页面，对 `response`、`thinking`、`work`、`wait`、`leisure` 完整播放；先在小档再在大档复核。R01 配置总时长依次为 1400/2300/2000/2200/2200 ms，正常终态依次为 P00/P00/P04/P04/P00，逐段姿势和毫秒值见 brief。实际间隔单独记录。逐姿势查看和时序播放各留 PNG、真实 UI JSON 及顺序/事件记录。本轮没有专用批量时序捕获 CLI，通过 Playwright 驱动真实页面控件并保存证据，辅助取证脚本放仓库外；不构造一个未运行的 JSON 代替页面导出。

必须覆盖：

1. 完整片段的姿势顺序、每段配置与实际时长、终态；工作/等待里书的相对位置与操作手变化。
2. 入口、主姿势、出口各触发一次改选和停止；快速连续改选后仅保留最新序列，没有旧帧回闪。
3. 手动暂停保持当前姿势与游标，恢复从该未取消序列的剩余时间继续；暂停时改选后不恢复旧片段。
4. Stop 回 P00；隐藏取消旧序列并保留当前姿势，重新可见仍静止。减少动态取消旧序列，response/thinking/work/wait/leisure 分别静止于 P01/P02/P04/P04/P05；关闭后保持静止。上述取消使旧暂停游标失效，不自动重放过期动作；记录实际 `visibilityState`、页面开关及系统/浏览器媒体条件。若使用合成可见性事件或媒体模拟，单独标明该场景的执行方式。
5. 连续切回 P00，核对与该时序页面预先保存、舞台设置相同的 P00 基准截图逐像素相同；输入图和工具源码在取证前后摘要一致。
6. 记录页面错误、外部请求、活动计时器/事件状态（仅按实际导出能力）、浏览器正常退出及失败时清理结果。

实际导出应为 `schemaVersion=1`、`kind=key-pose-animatic`、`previewVersion=pose-0.1`。核对 `sources` 和 `currentSource` 的摘要/尺寸/完整 `sourceRect`、`playback` 的姿势/脚本/阶段/游标、`observedElapsedMs`、`schedulerActive`、`events` 的总数与丢弃数；日志最近保留 250 条，截断后不能直接声称完整事件零丢失。`sourceCommit` 是取证者填写、未由页面验证，须由外层 manifest 绑定实际 Git SHA 和工具源码摘要；`visualStatus=pending` 另行关联本机原画目视结论。

本轮是离散关键图 animatic。P00 与持书图之间尚缺取书/收书原画，不把硬切回空手写成“收书已完成”；P03 正视、独立眨眼、八表情叠加和中间帧缺项分别记录。E06 是闭眼轻笑，不作为眨眼替代。原生、物理 2× 和 iPhone 结论留给对应平台。

### 4. 工程验证、报告与合并

先运行新时序的开发检查，并按实际失败定位必要修复：

```sh
node --test spikes/avatar/art-preview/tests/pose-preview-core.test.cjs
node --test spikes/avatar/art-preview/tests/pose-preview-browser.test.cjs
python3 scripts/local_checks.py art-preview --output-parent "$QIGUANG_POSE_CHECKS"
```

真实原画审阅与工具合成测试分开登记。回写 `docs/quality/qiguang-keyposes-timing-c03-r01-2026-11-26.md` / `.json`、brief、相关导航、#77 和对应 PR：准确列出已完成素材、待修正项、时序版本、逐件观察、所用源码/素材摘要、环境和证据索引。需要重画时指出文件/姿势、位置、背景、尺度及实际截图；保留原件和已有完成阶段，按[绘图与验收](../README.md#绘图与验收)流程直接返修。

提交完全部必要修改后，在**最终干净 PR head**运行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 scripts/local_checks.py --output-parent "$QIGUANG_POSE_CHECKS"
```

`contracts`、`synthetic`、`art-preview`、`native-workshop` 必须全部为 0，`clean_commit=true`，被测 SHA 等于最终 PR head，运行前后工作树干净。head 变化后重新核验，行为变化补验受影响的原画场景。PR 记录完整 SHA、平台、四组退出码、summary 摘要和脱敏证据索引。

六姿势交付、原画静态/时序审阅、lifecycle、最终四组和审查全部完成后，按既有授权合并并将 #77 关闭为 Completed；未完成项如实保留，不以工具运行成功代替美术通过。本轮不改原生播放器/常驻逻辑，因此不新增 30 分钟常驻；既有 `native-workshop` 门禁照常执行。

### 5. 回报格式

1. PR / Issue、最新 main、最终被测 head、是否合并、工作树前后状态。
2. P00 字节保留结果，P01–P05 实际文件/修订号、尺寸/bytes/SHA、交付 ZIP 与清单摘要。
3. 六姿势分别的静态目视结论、时序原画观察和具体待修项；缺帧、E02 正视、后续动作能力保持准确状态。
4. 实际静态及 lifecycle PNG/UI JSON 数量、各场景证据索引、系统/Node/Playwright/Chromium、DPR/缩放、CSS/PNG 尺寸口径、错误/请求/清理结果。
5. 四组退出码、`clean_commit`、summary SHA、取证提交及素材/源码摘要对应关系。
6. 本阶段完成依据、仍未执行的范围和下一项具体美术交付。
