# ART-W04 · 栖光 C03 工作装首稿本地 Codex 任务

**日期：** 2026-11-27 · **Issue：** [#105](https://github.com/lgw2023/U-AETHERIA/issues/105)。
**当前状态：** W01 已完成本机原画验收，32 对证据及四轮零差异返回见[阶段报告](../../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)。最终干净提交的四组门禁见 [PR #107](https://github.com/lgw2023/U-AETHERIA/pull/107)。以下保留复验步骤。

## 可直接粘贴的简版

```text
请接手 U-AETHERIA Issue #105 / ART-W04「栖光 C03 书桌工作装 E02 首稿」的本机原画审阅与合并收尾。先读最新 AGENTS.md、CONTRIBUTING.md 和 docs/art-direction/prompts/qiguang-work-outfit-local-codex-2026-11-27.md，核对远端 main 与对应 PR；启动基线为 08326e5dc72da95d2d9323781e8e83a411b17ffe，保留 ART-W07 #103/#101、ART-W06 #99/#97、R02、DeepSeek/A9/A10 及后续主线成果。

接收仓库外交付包，核对 CRC/清单、C03 原件和工作装 W01 的字节、SHA-256、1086×1448 RGBA 与完整解码；两格对照板各格应等于源图。W01 文件为 qiguang-work-outfit-c03-e02-w01-raw.png，1,029,511 bytes，SHA-256 050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb。C03 为 e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63。

复用现有 index.html 的 single 模式和 capture-review.cjs --with-guides，两张原图分别捕获，两档四背景共16对、参考线4对；逐张实看。再在同一舞台做两档×浅深底共4轮「基础装→工作装→基础装」，保存真实页面导出JSON和原始截图。重点看E02脸、短发/星饰侧别、头脚落点、短袖/马甲、前臂手指与深底透明边。两格板仅供离线对照，不当4×2表情表导入。不要为单图增加W07白名单或把基础装动作登记为工作装能力。

按实际结果回写阶段MD/JSON、brief、导航和Issue/PR。修复阻断项后，以DCO提交；在干净最终head运行 git diff --check、python3 -B spikes/avatar/public_guard.py、python3 scripts/local_checks.py，记录起止SHA、平台、四组退出码、clean_commit与summary摘要。保持Actions关闭，使用当前登录账户。适用原画检查及四组全部通过、最终head与证据一致后按既有授权合并并关闭#105；核对合并树与受测树。汇报实看结论、实际证据数量、文件摘要、门禁、受测/合并SHA及下一项衣装制作；未执行项如实标注。
```

## 1. 目的、输入与必读资料

目标是确认 W01 与 C03 基础装在同一画布下仍为同一位栖光，并给短袖／马甲工作装的静态首稿作出可追溯结论。本轮不扩展表情、动作或运行时契约。

必读：

- 根目录 `AGENTS.md`、`CONTRIBUTING.md`，以及[文档协调](../../implementation/documentation-coordination.md)和[本地门禁](../../delivery/ci-cd.md)。
- [外观总览](../README.md)、[交付计划](../delivery-plan.md)、[本轮 brief](../qiguang-work-outfit-production-brief.md)、[正式角色设定](../official-character.md)、[衣装体系](../outfit-system.md)、[Q 版规格](../chibi-design.md)、[美术质量验收](../asset-quality-standard.md)。
- [C03 制作基线](../qiguang-c03-selection-review.md)、[W07 已完成报告](../../quality/appearance-studio-prototype-r01-2026-11-27.md)、[预览器运行和捕获说明](../../../spikes/avatar/art-preview/README.md)。

先核对最新 `main`、PR head、工作树及后续提交；保留所有已验收修改。新图包、原件和证据均放仓库外当前账户可写目录，使用明确的输入路径，不覆盖历史证据。若工作树已有用户改动，另建可写独立检出。

| 原图 | bytes | SHA-256 |
|---|---:|---|
| `qiguang-master-c03-e02-raw.png` | 1,081,243 | `e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63` |
| `qiguang-work-outfit-c03-e02-w01-raw.png` | 1,029,511 | `050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb` |

两图均须完整解码为 1086×1448、8-bit RGBA。输入 ZIP、文件清单、对照板名称及各摘要以交付包和阶段 JSON 为准。核对原件字节后再查看，不重编码原图。

## 2. 静态捕获与实际审阅

在当前账户准备仓库外、父目录可写的 `ART_W04_PACK` 和新的 `ART_W04_EVIDENCE`。如系统默认临时目录不可写，设置 `TMPDIR` 到当前账户可写目录。不要修改系统目录权限。

从仓库根运行两次既有捕获器，输出目录必须为新的或空的目录：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$ART_W04_PACK/raw/qiguang-master-c03-e02-raw.png" \
  --output-dir "$ART_W04_EVIDENCE/base" --layout single --with-guides

node spikes/avatar/art-preview/capture-review.cjs \
  --image "$ART_W04_PACK/raw/qiguang-work-outfit-c03-e02-w01-raw.png" \
  --output-dir "$ART_W04_EVIDENCE/work" --layout single --with-guides
```

每图产生 8 对四背景 PNG/UI JSON 与 2 对浅底参考线辅助证据，共 20 对。逐张目视，捕获器的 `complete` 不直接改为美术通过。检查实际画布、source frame、CSS 边界、整数外包围、截图与 UI JSON 的来源摘要，原始截图不缩放、不裁改。当前 single 模式显示“固定原图”，实际导出为 `expression: null`、`source.expressionOrder: null`，`source.frame` 为完整原图。E02 由原画与制作记录确认，保留真实 JSON，不把字段改写为自动表情识别结果。

两格无标签表用于离线并排和格内像素比较。现有 `index.html` 只接受单图或固定 4×2 表情表，不将两格表导入表情模式，不修改工具以绕过此布局。

审阅填写以下事实：

1. C03 与 W01 的脸型、平静眉眼口形、墨蓝短发、紫金眼色、金星垂牌是否仍可辨认为同一角色；星饰在画面右、腿带在画面左。
2. 白短袖与深马甲在小档是否分明，前臂、腕饰、手指、腰带、裤腿和双靴是否完整；原披肩和长衣摆是否已去除。
3. 深底发梢、短袖边缘、裸露手臂、马甲与靴缘有无明显光边、碎点或透明缺损；四种背景分别记观察。
4. 记录头顶、脸与双靴的实际变化。已知 alpha ≥128 半开外包围由 `[144,83,943,1323]` 变为 `[142,79,945,1323]`；上沿差 -4 源像素、下沿相同不等于部位逐像素恒等。

## 3. 同舞台往返与退出

在同一个 `index.html` 页面分别设定 186×248、372×496 CSS px，以及浅／深底，完成至少四轮「基础装 → W01 → 基础装」。每一步都等待实际图像导入完成，保存原始舞台截图及页面真实下载的 JSON；记录各次导入来源，不能用手工拼装对象代替 UI 导出。

观察头部位置、脸宽、手掌、腰线及脚底是否突跳；返回 C03 后与本页本档的首张基础装截图逐像素比较。换装图的像素本就不同，不要求它与基础装恒等。必要时增加一轮复看具体差异，避免重复全量旧表情和 R02 验收。

页面保持静态，减少动态开关不应产生衣装演出。记录导入失败时的实际行为、页面错误和外部请求；验证真实重载回空舞台、正常关页及浏览器退出，清理结果以当前工具真实输出为准。本轮不安排新的30分钟常驻，也不宣称物理2×屏、iPhone或工作装原生接入已验。

## 4. 回写、门禁与合并

将原件核验、20 对静态证据、同台往返数量、逐项观察、修订结论和真实清理结果写入 `docs/quality/qiguang-work-outfit-c03-r01-2026-11-27.md` 及同名 JSON。公开文档只记文件名、摘要和脱敏索引；私有 PNG、截图、录像及机器绝对路径留仓库外。

同步本轮 brief、制作导航和 #105。本稿通过时只关闭 E02 首切片，ART-W04 总项仍需工作装表情、侧背、动作及分层。W07、W06、基础装 R02 与主工程 A11 的实现和状态保持各自归属。

必要修复完成后以 DCO 提交。最终干净 head 从仓库根执行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 scripts/local_checks.py --output-parent "$ART_W04_EVIDENCE/checks"
```

四组必须来自同一最终提交，记录 `contracts`、`synthetic`、`art-preview`、`native-workshop` 退出码、实际平台／工具版本、运行前后 SHA、`clean_commit`、证据目录和 `summary.json` 摘要。如因临时目录或检出父目录不可写失败，保留失败记录，迁至当前账户可写目录后完整重跑；不能把失败组当作跳过。最终 head 再发生变更，按实际差异更新证据并完成规定门禁。

适用原画审阅与最终四组均通过，PR head 与受测 SHA 一致、无阻断意见后，按已有授权合并并将 #105 关闭为 Completed；核对合并文件树与受测树一致，确认 Actions 保持关闭。若需返修，列明具体部位与源像素差，Issue 保持开放。

## 5. 回报格式

- **提交：** 启动 main、实际取证源码提交、最终受测 head、合并 SHA／文件树，以及 Issue/PR 状态。
- **输入：** ZIP CRC、清单计数、两张原图大小／SHA／画布、C03 原件恒等和对照板格位核验。
- **原画：** 两档四背景、参考线及同台往返的实际数量；身份、工作装结构、头脚差异与透明边观察，明确通过或具体返修项。
- **运行：** 实际静态控制、导入／重载／关页、错误与外部请求、清理结果；离线板和网页证据分开计数。
- **门禁：** 四组退出码、平台、起止 SHA、`clean_commit`、最终摘要与仓库外索引。
- **下一交付：** 仅在 W01 稳定后安排工作装持书关键姿势与手／袖／书遮挡；表情、视角和分层按各自制作进度继续。
