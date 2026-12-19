# macOS 安装与运行

## 当前 Mac 的固定应用入口

在已准备开发依赖的 macOS 登录账户中，从干净 checkout 执行一次构建。使用项目 Python 3.12 环境、Node.js 22.12+、由 `m0/runtime/package-lock.json` 锁定的 DSH，以及 Xcode 的 macOS 工具链。下面的命令适用于在主 checkout 已按项目说明准备 DSH 和本机美术的机器。独立工作树可把 `LOCAL_RUNTIME` 和 `LOCAL_ART` 指向原有绝对路径。

```sh
LOCAL_RUNTIME="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
LOCAL_ART="$PWD/references/AI角色素材精选_八模型_2026-11-24"
"$HOME/.venvs/u-aetheria-checks/bin/python3" -B spikes/avatar/local_app/prepare.py \
  --node "$(command -v node)" --dsh "$LOCAL_RUNTIME" --art-pack "$LOCAL_ART" \
  --output "$HOME/Applications/U-AETHERIA.app"
open "$HOME/Applications/U-AETHERIA.app"
```

之后在 Finder 的个人「应用程序」目录双击 U-AETHERIA。在「开始使用 · 本机连接」核对 Core 资料目录。首次使用已填入 `~/Library/Application Support/U-AETHERIA/Local/Core`。可直接核对默认值，选择「启动本机 Host」，点击「保存并连接」。新资料启动 live Core，文字服务显示「未配置（停用）」。选择「连接已有 Host」时，填写正在运行的 Host 的状态目录。再次打开会显示上次保存的路径与模式，确认后继续。Core 目录须归当前用户所有且权限为 0700，完整 `host.sock` 路径最多 103 个文件系统编码字节。若默认路径过长，请在资料目录栏填入更短的绝对路径。新资料可用尚未创建的目录或空的私有目录。恢复原资料时选回含 `core.sqlite` 的原目录；原库缺失时先恢复备份。

已连接后点「角色、文字服务与会话…」，在快捷聊天里新建或选择角色。点「新建会话」创建并绑定第一会话，或选择已有会话后点「绑定」。「文字服务…」可稍后设置。首次发送前按下文核对并启用服务。在快捷聊天的「角色记忆」中打开「记忆与陪伴概览」可核对当前绑定的服务和授权状态。记忆发现凭据和会话用途授权均可跳过。归档资料通过原管理窗口恢复。Host 报告实际装载的凭据来源和目标可用性。

启动配置在 `~/Library/Application Support/U-AETHERIA/Local/profile.json`，各 Core 的窗口偏好、绑定、聊天草稿和待决请求在同一启动配置目录的 `ui/` 下。数据库、运行时缓存和服务配置位于选定的 Core 目录。修复损坏配置时，在启动页重新填写原资料路径并保存。关闭窗口后桌宠继续运行，重新双击应用可唤回连接页。「更换资料并退出」或「退出应用」会等待本次启动的链路结束。外部 Host 继续工作。重开后可另选目录或模式。

构建产物采用本机 ad-hoc 签名。`Contents/Resources/build.json` 记录源码提交、自有文件摘要、Renderer 身份及外部运行时引用。应用可移动至其他本机路径。缺依赖时打开「准备与依赖修复…」核对实际路径，按上面的命令从干净提交生成新应用，再选回原资料。更新应用时先退出并保留旧包，给新构建一个空闲的输出路径。私有美术继续从准备时指定的素材目录按哈希加载，缺图使用原有文字降级。

## 在 Finder 中设置文字服务凭据

1. 打开应用，选择 Core 资料目录，点「启动本机 Host」「保存并连接」。在「角色、文字服务与会话…」中打开「文字服务…」。新资料的文字服务初始为停用。
2. 填写服务名、Messages base URL、模型、凭据引用、调用额度及输出上限，选择允许的数据类别。凭据引用使用 `AETHERIA_` 开头、`_KEY` 结尾的名称。点「离线核对」，检查展开的 Messages POST 地址。核对会保存当前草稿；也可单独点「保存草稿」后离开。离线核对只检查本机配置、目标和可用性。
3. 回到「本机连接」窗口，点「管理已核对目标的凭据…」。核对资料目录、Owner、服务、接收方、凭据引用和当前来源，点「停止本应用的连接并管理」。Host、Core、DSH 和桌宠退出后，安全输入框可用。输入 key，点「保存或替换凭据」。看到「已保存，尚未连接」后，留在当前窗口。
4. 核对原资料目录，直接点「保存并连接」，再点「角色、文字服务与会话…」。连接页显示下次装载的钥匙串目标以及本次 Host 的加载结果。「文字服务…」显示 Core 当前已应用的路由。首次使用需对恢复的草稿重新「离线核对」，然后显式应用。实际鉴权结果以发送后的回执为准。
5. 替换同一目标的 key 时，再次离线核对、停止自有连接、输入新值并保存。移除时，在同一位置点「移除凭据」。原角色、历史和累计额度保存在 Core。移除后重开会显示缺项，系统继续使用已选择的钥匙串来源。
6. 从已启用的 A 切到 B，先在「文字服务…」点「停用文字服务」，再填写并核对 B。停止、保存并重新连接后，核对并应用 B。回到已有钥匙串项的 A 时，确认选定 A 并停止，看到「已保存，可读取」即可直接重连。

资料或路由在核对后变化时，重新连接并核对保留的草稿。外部 Host 的来源和运行状态在「文字服务…」查看，其凭据由启动它的应用管理。开发 CLI 可继续通过对应的环境变量提供 key。

本机 ad-hoc 签名更新可能影响钥匙串访问。若显示「钥匙串未授权」，断开自有连接后点「系统授权并重新读取」，在 macOS 提示中核对应用与项目项。本机曾观察到搬移后可读、删除需回到原路径。更新前保留原包，可将原包放回原位置，移除旧项，再在新包中重新输入。

## 发行规划

### 安装前

确认目标 macOS 版本和处理器架构位于本次发布支持矩阵。最低版本和 Intel 期限待首轮实机确定。发行包应有 Developer ID 签名和 Notarization 状态说明。

### 首次启动

1. 安装应用并确认签名。
2. 确认发行包提供的资料目录。
3. 启动 Companion Core 并执行 schema 检查。
4. 初始化专属 DSH_HOME/profile。
5. 由用户配置模型凭据；可以跳过并保留已创建角色，聊天显示未配置。
6. 按 [ADR-0013](../decisions/0013-progressive-disclosure.md) 分别询问前台应用、空闲状态和截图能力，均可跳过。用户实际启用时才请求所需 OS 权限；麦克风、通知及后续功能在相关使用场景单独说明与请求。截图采集不同时授予保存、模型处理或长期记忆用途。
7. 在设置中查看各项能力状态。

### 数据目录

应用、运行时、角色数据库、资源包、缓存、日志和备份分开管理。目录结构和具体路径待打包 Spike 决定。卸载界面必须分别提供“移除应用”和“删除角色数据”。

### 发布验收

在无 Node/Python/DSH 开发环境的干净账户安装；验证登录启动、托盘/窗口生命周期、权限拒绝与撤回、睡眠恢复、升级、回滚和卸载。

## R-P7 独立包候选（仅本机隔离验收）

在干净的 Apple Silicon 检出中构建。构建机使用 Xcode 命令行工具和 uv 的 CPython 3.12.12。输出目录必须新建。缓存可复用，首次从 Node 与 npm 下载，按摘要校验。

```sh
native=spikes/avatar/native
py="$(uv python find 3.12.12)"
"$py" -B "$native/release.py" --output "$OUT" --cache "$CACHE" --python "$py" --avatar-key "$PUBLIC_POINT"
"$py" -B "$native/smoke.py" "$OUT/image/U-AETHERIA.app"
```

公钥是非压缩 P-256 公共点，65 字节。省略 --avatar-key 时只提供聊天。加载顺序为私有资料目录、应用 Resources。stage.avatar.sig 使用 ECDSA SHA-256 DER，对整个 stage.avatar 签名。只将验证成功的快照交给 C03Metal。普通构建禁止携带原画、角色包及私钥。验收可另传 `smoke.py APP --package /path/to/stage.avatar`，须有同目录配套签名。自动冒烟仅选择离线分支，隔离目录在退出后清理。

运行时随包提供 CPython 标准库、Node 24.14.0、DSH 0.2.2-rc.5 元数据和文字工作进程所需公开包，不需要 Homebrew、npm、Pillow 或开发目录。完整 DSH SDK、专用模型主动生成和后台模型提取链不随包，专用 SDK 调用返回不可用。普通聊天与本地短句邀请独立工作。版本、提交、依赖清单在 Resources/build.json，链接审计与映像摘要在 verification.json。异常信号只在资料目录 native-crash.log 记录固定文本。

缺少 Developer ID 时只做本机 ad-hoc 签名。正式流程须另行授权，在发布环境提供 DEVELOPER_ID_APPLICATION 和 NOTARY_KEYCHAIN_PROFILE 后才提交公证并装订 DMG。此候选不用于正式分发，仍需完成发行清单中的权限、最低系统、隐私、软件物料、签名、公证及恢复验证。回退时退出独立宿主再打开旧应用，两个默认资料目录分开保留。
