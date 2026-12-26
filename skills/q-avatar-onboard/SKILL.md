---
name: q-avatar-onboard
description: 参考用户提供的 Q 版人物设计图或角色设定图，把 Q 版立绘、AI 娘接入 U-AETHERIA 的 R 线桌宠和受管侧栏。用于“参考这个 Q 版人物设计图，帮我将这个 Q 版图适配接入到本项目中”等接入请求，涵盖补绘、拆层、双包签名、多角色菜单、独立宿主和 180 秒验收。真人 H 线、单纯画图和普通代码审查不触发。
---

# 从设定图到可运行桌宠

从仓库根目录运行以下命令。优先使用已启用的本地副本。遵守项目 AGENTS.md 和所给参考图的使用范围。仅在仓外处理角色资产及本机密钥，禁止把图稿、签名材料、诊断日志上传或提交。只在本机交付。无需操作 Gemini。

1. **检查工作台**。查看 [五个工具的版本](references/external-tools-lock.json)，确认工作台为可信目录。在没有已有工作台时使用默认同级目录。运行 `python3 -B .agents/skills/q-avatar-onboard/scripts/ensure_workbench.py`。不得更换已有密钥。以用户选定的正面定稿为唯一锁型母版。先按[图像契约](references/rline-floatmt1-contract.md)在仓外标注原图坐标，写入 $POINTS。提取角色中文名和唯一的英文 slug。
2. **建立任务**。设 `Q=.agents/skills/q-avatar-onboard/scripts/onboard_q_character.py`。执行 `python3 -B "$Q" init-seed --seed "$INPUT" --landmarks "$POINTS" --name "$NAME" --slug "$SLUG"`，检查输出目录中的 seed.png、role.json 和 art_tasks.json。多栏按最高且靠左的孤立轮廓选取。遇到文字、连体或复杂背景时用内置绘图提纯正面全身，再用新 slug 初始化。核对双眼、身体及尾巴位置。
3. **补绘**。读取[图像契约](references/rline-floatmt1-contract.md)。如已有同源审定补绘，核对原图摘要和角色后通过 `--art-dir` 复用。否则以 seed.png 和允许的参考为依据，调用 Codex 内置绘图生成缺失素材。按 art_tasks.json 的分组批次出透明原画，直接将 seed.png 复制为 full/E02.png。无五官底板仅局部补绘，禁止全身重画、拉伸和镜像。按角色设定逐组完成表情、眼口、道具与正背侧步态，归一到 redraw 下对应路径。逐图检查眼口位置、背面、手指、衣饰、道具、脚底和透明边。沿用角色本身的配色。缺图就补画，禁止用程序占位冒充成品。
4. **配准和拆层**。执行 `python3 -B "$Q" decompose-and-export --slug "$SLUG"`。检查 geometry-lock.json、front-check.json、motion-check.json、registration.json、eye-grid.png、faceless.png、editable.psd 和 perch/expressions-real.png。对照原稿检查眨眼闭合、瞳孔、嘴角和侧栏面部拼接。失败时修复对应组件再运行本步。
5. **打包**。执行 `python3 -B "$Q" compile-and-sign --slug "$SLUG"`。检查 fp1、portrait 的 matrix.log，核对 routes.log 与 overview.png。按[主线接入说明](references/mainline-3909c15a-integration.md)核验宿主能力及限制。
6. **组装和实测**。干净提交上执行 `python3 -B "$Q" assemble-and-verify --slug "$SLUG"`，已有同一信任根的角色用可重复的 `--previous "$AVATAR"` 传入。打开 six-stages.png 等高对比图，核对发顶、眼线、下巴、腰带、膝盖和鞋底。检查 acceptance.json、进程退出与仓库状态。报告实际提交、素材来源、三进程指标、未验项目，提供本机启动器、图片和输出目录的绝对路径。任何门槛未通过均保留原始证据并明确报告。

已备齐同源补绘时，可用 `build --seed "$INPUT" --landmarks "$POINTS" --slug "$SLUG" --name "$NAME" --art-dir "$ART"` 串行完成。无绘图环境的冒烟测试才允许在初始化时传 `--art-mode procedural-fallback`，只运行到双包测试，不能用于正式验收。
