# 本地 Codex：ART-W07 外观工作室原型验收

复制下面内容给本地 Codex。对应 [Issue #101](https://github.com/lgw2023/U-AETHERIA/issues/101)，已有任务单继续更新。

```text
继续 U-AETHERIA Issue #101 / ART-W07 外观工作室原型的本机验收与合并收尾。

先读取最新 AGENTS.md、CONTRIBUTING.md、docs/delivery/ci-cd.md，核对远端 main 和本任务 PR。启动基线是 PR #99 合并提交 1544b57312fe83db0989facb55d6802899cb9cea；有后续更新则保留并整合。ART-W06、C03/R02、DeepSeek/A9 已验收；并行 AVA-A10 角色创建/档案编辑成果也要保留。GitHub Actions 保持关闭。采用当前登录账户、仓库外证据目录和可写独立检出。

必读：
- docs/art-direction/appearance-studio-production-brief.md
- docs/quality/appearance-studio-prototype-r01-2026-11-27.md 及同名 JSON
- docs/ui-ux/screens/avatar-appearance-studio.md
- docs/specifications/outfit-and-presentation-binding.md
- docs/art-direction/qiguang-native-sample-production-brief.md
- spikes/avatar/art-preview/README.md

目的：验证 studio-preview.html 的资源选择、真实原图预览、双形态表情、R02完整轮和明确标注的应用状态演示。预览不改“当前使用”；首帧成功还须当前请求的绑定确认才能显示“已应用（演示）”。本页不写Core Binding，不创建角色，不新增工作/休闲装或Live2D。

输入：优先复用 PR #99 已核准的 W06 原件样本目录，或按W06 brief用已核准全身八表情、半身八表情、R02目录重新准备；完整包43路/42PNG，R02为27图/32段/8360ms。C03单图须为1086×1448、1081243bytes，SHA-256 e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63。原画目录显式指定，禁止全盘扫描；私有PNG、包、截图、录像不入Git。

操作：
1. 运行引用目录 --check 和原型逻辑/Chromium测试。失败先修复再重跑相关项目；合成输入与原画分别记录。
2. 浏览器直接打开 spikes/avatar/art-preview/studio-preview.html，先查空态与仅导入C03单图：只有E02静态可用，半身、其余表情和动作不伪装为已提供。
3. 导入完整原件样本。记录实际浏览器、DPR、缩放、视口。实际查看186×248与372×496 CSS舞台的浅深底、全身/半身各八表情；重点E01/E06、E02/E07、E03/E08。只记录本页面新观察，不重做旧阶段全量验收。
4. 两档各正常播放一次R02完整轮，运行中不插截图阻塞时钟。核对32段与自然终态P00、M02 120ms、B06 1600ms、P04回视400ms、M01 120ms、末段P00 300ms；保持既有原图和配置。另测改选、Stop、页面/系统减少动态及受控隐藏，注明合成可见性事件。
5. 检查“正在预览”与“当前使用（演示）”：仅首帧不应用；确认后才更新；失败、取消、迟到/错请求回执保留旧确认。查看折叠面板中的missing/unsupported/rights-restricted演示；这些不是实际Core或许可结论。
6. 完整包/单图往返、缺图/错摘要/损坏导入、后发导入、预览与当前使用共同引用、清空、播放中真实reload及正常关闭。确认旧图不被提前释放，最后计时器和Blob URL归零；以页面实际JSON导出记证，事件有丢弃则分批导出并核对合并缺口。
7. 检查桌面宽窗口和窄窗口：主要控件可达、无意外横向溢出、键盘顺序和焦点清楚。窄屏浏览器不算iPhone验收。截图按原始整数外包围保存，不重采样，不把两倍CSS尺寸当物理2×。
8. 回写阶段MD/JSON、brief、导航和Issue/PR：代码检查、合成运行、C03单图、完整原件目视分别给结果。只改必要问题，保护现有预览器、W06原生工具和DeepSeek。

必要命令（证据输出到仓库外）：
python3 -B spikes/avatar/art-preview/export-studio-reference.py --check
python3 -B spikes/avatar/art-preview/verify-review-index.py --output <证据目录>/input-index.json
python3 -B spikes/avatar/public_guard.py
git diff --check
cd spikes/avatar/art-preview
npm ci --ignore-scripts --no-audit --no-fund
npm test
npx --no-install playwright install chromium
AVATAR_PREVIEW_ARTIFACTS=<证据目录>/browser npm run test:browser
cd ../../..
python3 scripts/local_checks.py --output-parent <证据目录>/final-checks

若需指定已安装的Chromium，可使用AVATAR_PREVIEW_BROWSER_EXECUTABLE（工作室专项也接受PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH），并记录实际版本；默认仍使用锁定Playwright的浏览器。本轮不新增30分钟常驻，只执行既有native-workshop门禁。

完成条件：专项通过、无阻断返修；文档完成后在最终干净PR head完整运行contracts/synthetic/art-preview/native-workshop，四组均0、clean_commit=true、起止SHA一致。提交含DCO。按已有授权核对受测head后合并，核对合并树并关闭Issue #101为Completed；任何未运行/失败必需门禁不能写通过或合并。

回报：最终head/合并main/树SHA；输入目录计数及摘要核验；实际UI观察与两档实播时长；控制/回执/清理结果；原始PNG与UI JSON计数及索引SHA；四组退出码与summary SHA；修复项及下一交付。完整证据保存在仓库外，公共报告仅写脱敏索引与摘要。
```
