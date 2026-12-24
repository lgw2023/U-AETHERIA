# U-AETHERIA 可选技能

`skills/` 跟随 Git 版本管理。克隆后默认不安装。管理器只在本仓库创建被忽略的普通文件副本，原稿、外部工具、私钥和交付物留在仓外。首次使用需要 Python 3.12 或更新版本。请在仓库根目录执行。

```sh
python3 skills/manage.py list
python3 skills/manage.py verify
python3 skills/manage.py enable q-avatar-onboard
python3 skills/manage.py status
```

在当前仓库新开 Codex 会话，附上获准使用的正面设定图，输入「参考这个 Q 版人物设计图，帮我将这个 Q 版图适配接入到本项目中」。也可以显式指定 `$q-avatar-onboard`。已开启的会话可以直接读取 `.agents/skills/q-avatar-onboard/SKILL.md`。脚本负责工程步骤，缺失的原画由会话内的 Codex 按任务表补绘。已有同一角色的审定图稿可以离线重建。

## 工作台与验收

- 完整构建使用 Apple Silicon macOS、Xcode 和 Metal 工具链，需有当前登录图形会话、Git、uv、Node、pnpm、pkg-config、Cairo 和 libpng。用 `uv python install 3.12.12` 准备主线锁定的宿主解释器。普通管理命令仅用 Python 标准库。
- 可信工作台由 `AETHERIA_WORKBENCH_DIR` 指定，默认是仓库同级的 `U-AETHERIA-Workbench`。首次运行会联网获取锁定仓库、安装构建依赖和生成本机测试密钥。已有工作台可复用离线子集清单、工具、运行时缓存和密钥。私钥仅归本机所有，禁止共享工作台。没有正式签名或公证步骤。
- 按[操作规约](q-avatar-onboard/SKILL.md)分步运行。任务保存在工作台的 `05_deliverables/q-avatar/<slug>/`。同名任务通过阶段命令续作。保留工作台原路径，用验收通过后生成的 .command 启动。每个任务使用独立的本地资料。不要直接运行裸 App。
- [宿主说明](q-avatar-onboard/references/mainline-3909c15a-integration.md)列出体验版的静息优化、构建来源、九槽审计和 180 秒门槛。工作台的工具和运行时仅用于本地制作，仓内不分发任何角色图稿。
- 如需运行管理器回归，执行 `python3 -m unittest discover -s skills/tests -v`。合入前还要在干净提交上运行项目本地检查和真实角色专项验收。

## 更新和停用

```sh
python3 skills/manage.py sync --all
python3 skills/manage.py disable q-avatar-onboard
```

enable、sync、disable 支持技能名或 `--all`。sync 仅更新已启用的副本。管理器拒绝符号链接和未受管或已被编辑的副本。若有手改，先另存差异，再恢复副本。停用后保留其他技能，删除已空的本地安装目录。不会改写用户全局配置。

## 新增技能

在 `skills/<skill-id>/` 新建 SKILL.md、agents/openai.yaml、必要的 scripts/ 和 references/。标识使用小写英文、数字和短横线。参照现有包的简明 YAML 格式，前言用单行 name 和 description，界面字段用双引号字符串，policy 的 allow_implicit_invocation 用布尔值。脚本通过相对路径找到仓库，兼容源码及本地副本。只提交一方 UTF-8 文本，对第三方工具记录公开地址、固定提交、许可证标识和用途。用 verify 审计整棵源码树，再覆盖启用、更新、越界拒绝、停用和实际调用。
