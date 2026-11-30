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

之后在 Finder 的个人「应用程序」目录双击 U-AETHERIA。在「开始使用 · 本机连接」核对 Core 资料目录。首次使用可选一个新的短路径，选择「启动本机 Host」，点击「保存并连接」。新资料启动 live Core，文字服务显示「未配置（停用）」。选择「连接已有 Host」时，填写正在运行的 Host 的状态目录。再次打开会显示上次保存的路径与模式，确认后继续。Core 目录须归当前用户所有且权限为 0700，完整 `host.sock` 路径最多 103 个文件系统编码字节。

已连接后点「角色、文字服务与会话…」，在快捷聊天里新建或选择角色。「文字服务…」支持离线核对、启用和停用，也可以直接关闭，稍后设置。通过「管理会话…」创建或选择会话并显式绑定，输入消息后点击发送。归档资料通过原管理窗口恢复。Host 报告凭据是否可用。连接模式使用外部 Host 的启动环境，自有 Host 使用本次启动取得的 `AETHERIA_*_KEY` 引用。Finder 启动时可能缺少终端中设置的变量，服务窗口会显示实际缺项。

启动配置在 `~/Library/Application Support/U-AETHERIA/Local/profile.json`，各 Core 的窗口偏好、绑定、聊天草稿和待决请求在同一启动配置目录的 `ui/` 下。数据库、运行时缓存和服务配置位于选定的 Core 目录。修复损坏配置时，在启动页重新填写原资料路径并保存。关闭窗口后桌宠继续运行，重新双击应用可唤回连接页。「更换资料并退出」或「退出应用」会等待本次启动的链路结束。外部 Host 继续工作。重开后可另选目录或模式。

构建产物采用本机 ad-hoc 签名。`Contents/Resources/build.json` 记录源码提交、自有文件摘要、Renderer 身份及外部运行时引用。应用可移动至其他本机路径。缺依赖时打开「准备与依赖修复…」核对实际路径，按上面的命令从干净提交生成新应用，再选回原资料。更新应用时先退出并保留旧包，给新构建一个空闲的输出路径。私有美术继续从准备时指定的素材目录按哈希加载，缺图使用原有文字降级。

## 发行规划

## 安装前

确认目标 macOS 版本和处理器架构位于本次发布支持矩阵。最低版本和 Intel 期限待首轮实机确定。发行包应有 Developer ID 签名和 Notarization 状态说明。

## 首次启动

1. 安装应用并确认签名。
2. 选择资料目录（默认位置待定）。
3. 启动 Companion Core 并执行 schema 检查。
4. 初始化专属 DSH_HOME/profile。
5. 由用户配置模型凭据；可以跳过并保留已创建角色，聊天显示未配置。
6. 按 [ADR-0013](../decisions/0013-progressive-disclosure.md) 分别询问前台应用、空闲状态和截图能力，均可跳过。用户实际启用时才请求所需 OS 权限；麦克风、通知及后续功能在相关使用场景单独说明与请求。截图采集不同时授予保存、模型处理或长期记忆用途。
7. 在设置中查看各项能力状态。
8. 可选配对 iPhone。

## 数据目录

应用、运行时、角色数据库、资源包、缓存、日志和备份分开管理。目录结构和具体路径待打包 Spike 决定。卸载界面必须分别提供“移除应用”和“删除角色数据”。

## 发布验收

在无 Node/Python/DSH 开发环境的干净账户安装；验证登录启动、托盘/窗口生命周期、权限拒绝与撤回、睡眠恢复、升级、回滚和卸载。
