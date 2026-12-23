# 本地 Codex 阶段任务：栖光 C03 八表情 R01

**关联：** [Issue #69](https://github.com/lgw2023/U-AETHERIA/issues/69)
**工作分支：** `art/qiguang-expressions-c03-20261125`
**启动 main：** `d064f8975850cd2de63c48216ed42e372acc037b`。开始时重新核对远端与 PR head，保留后来更新及本地工作。

## 可直接粘贴的任务

请接手 U-AETHERIA 栖光 C03 八表情 R01 的本机实际网页审阅和工程收尾。#61 / PR #67 已完成母版验收；本轮保留同一 C03 原件为 E02，新增七种表情和八格表，不重新设计角色。先读取最新 AGENTS.md、CONTRIBUTING.md、docs/delivery/ci-cd.md 及本任务引用文档，保持 GitHub Actions 关闭。在当前 macOS 登录账户自动执行，完成以下步骤，按既有授权在条件满足后合并。

### 1. 同步与输入核验

1. 核对最新 main、Issue #69 及本分支 PR；安全整合后来改动，不覆盖未提交工作。
2. 找到本轮独立交付包 `qiguang-expressions-c03-r01-2026-11-25.zip`，解压到仓库外。根据包内 README、FILE-MANIFEST.json、file-audit.json 和 sheet-assembly-manifest.json 核对所有文件大小、SHA-256、完整 PNG 解码及逐格 RGBA 相同结论。若包路径不同，使用实际位置。
3. 单张均为 1086 × 1448 RGBA；E02 的文件 SHA-256 必须为 `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63`，字节数 1,081,243。
4. 工具输入为 `qiguang-c03-r01-sheet-4x2.png`，4344 × 2896，四列两行无标签无间隔；不要导入带文字的对照板。顺序 E01–E04 / E05–E08，即 smile/calm/surprise/shy/pout/laugh/serious/sad。

必读：

- `docs/art-direction/qiguang-expression-production-brief.md`
- `docs/art-direction/expression-library.md`、`chibi-design.md`、`asset-quality-standard.md`
- `docs/quality/qiguang-expressions-c03-r01-2026-11-25.md` 与同名 JSON
- `docs/quality/qiguang-master-candidate-2026-11-25.md#browser-review`
- `spikes/avatar/art-preview/README.md`

### 2. 真实网页取证

先在干净 PR 提交上操作。把 `QIGUANG_DELIVERY` 设置为实际解压目录，`QIGUANG_REVIEW` 设置为仓库外新的空输出目录；后者的父目录须已存在。从仓库根执行：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$QIGUANG_DELIVERY/qiguang-c03-r01-sheet-4x2.png" \
  --output-dir "$QIGUANG_REVIEW" \
  --layout sheet-4x2 \
  --with-guides
```

若 Playwright 尚未安装，沿本地检查脚本/README 使用锁定依赖与本机 Chromium。已有依赖正常时不重复安装，也不启用 Actions。

应得到 64 个主场景、16 个参考线辅助场景，每个均有原始 PNG 和真实 UI 导出 JSON。核对：

- manifest 的 `status=complete`、`browser_closed=true`、页面错误/外部请求为 0。
- 八个 expression、0-based expression_index、source_frame 与行优先格位一致；每格源尺寸为 1086 × 1448。
- 两档舞台为 186 × 248 / 372 × 496 CSS px，DPR/缩放按实际记录。
- PNG 尺寸与 manifest 的整数外包围一致；每轴取整差为 0 或 1 px 时保留原始截图，不做重采样来凑整。
- 逐件复算截图、UI JSON、输入及 manifest 摘要，确认取证期间原图、源文件均未变。
- 失败时保留失败目录和原因，下一次使用新目录，不覆盖已有证据。

### 3. 实际目视及连续选择

逐张查看八种表情的四背景、两档大小和参考线。先看小档，再看放大细节；记录每表情的观察：

- 右星饰、左腿带、短发/翘发、上紫下金眼色与基础装保持。
- 完整头部、衣摆与双靴没有裁切；不同表情头部尺度、脸中心与站姿稳定。
- 深浅底、灰底与棋盘上的残底、白边、杂点按实际观察填写。
- 重点比较 E02→E01→E06、E02→E07、E03→E08；单独检查 E04 的目光/嘴部及 E05 鼓腮。
- 在同一舞台静止手动切换八表情并返回 E02，观察位置跳变与残留；记录操作顺序和实际结论，不把并排图或生成成功当成连续切换证据。

当前离线稿 E07 已修正首稿偏怒的眉势。若小尺寸确有辨识或构图问题，指出编号、区域、实际背景/尺寸与截图；保留原件与前稿，不自行换回旧中性角色、不单独裁紧/放大各格。需要修订原画时由本地 Codex 直接返修并复核，其余可执行工程继续完成。

### 4. 回写与最终检查

将真实环境、取证提交、逐组 PNG/JSON 摘要、逐表情目视结果和修订结论写回阶段报告/JSON；同步 Issue #69 和相关状态导航。图片及包含角色的证据留在仓库外，只提交脱敏文本、代码及摘要。保留 C03 已验收状态和 DeepSeek A2/A3/A4 记录。

工程改动限本阶段捕获工具/相关测试及文档，不扩展 Core、绑定、自动语义或原生播放器。工具测试当前为 6 项核心逻辑 + 10 个浏览器场景；新八格场景使用合成色块，验证真实截图像素和格位，但不代替上面的原画目视。

日常专项可运行：

```sh
python3 scripts/local_checks.py art-preview --output-parent "$QIGUANG_CHECK_EVIDENCE"
```

全部文档和修订提交后，在**最终干净 PR head**运行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 scripts/local_checks.py --output-parent "$QIGUANG_CHECK_EVIDENCE"
```

四组 contracts、synthetic、art-preview、native-workshop 都须为 0，`clean_commit: true`，且被测 SHA 与最终 PR head 一致。将此最终 SHA、实际平台、四组退出码、summary SHA-256 和证据索引写到 PR 正文。后续提交改变 head 时重新核验，不沿用旧 head 的总通过结论。保留真实网页取证原本的 SHA，不把历史 evidence 改写成后来的提交；若相关取证代码变化，重新捕获受影响场景。

满足项目条件、适用专项及审查完成后按已有授权合并，再核对远端 main 的报告/摘要和 Issue 状态。若仍有必需检查失败或未运行，保持 PR/Issue 开放，给出具体未完成项。无需另跑静态表情的 30 分钟原画常驻；将来涉及原生常驻仍执行 1800 秒标准，本轮 native-workshop 自带的合成短测照常运行。

### 5. 回报格式

1. PR URL、最终被测 head / 合并 SHA、最新 main，工作树前后状态。
2. 交付包及八格输入的 bytes / SHA / 尺寸，E02 与 C03 同一字节确认。
3. 实际系统、Node / Playwright / Chromium、DPR 与 CSS / PNG 尺寸口径。
4. 四组退出码、`clean_commit`、summary 与 capture manifest 摘要、仓库外证据索引。
5. E01–E08 的逐表情观察、三组重点对比、连续选择结论、具体待修项。
6. 完成/未完成事项，Issue #69 和下一阶段正侧背/匹配半身的状态。

美术、工具、原生/平台与来源发行分别记账。本轮结束标准是可以审阅的八表情交付和真实本地验收，不把 4×2 审阅表宣称已接入原生桌宠。
