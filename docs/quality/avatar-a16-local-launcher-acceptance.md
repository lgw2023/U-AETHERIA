# AVA-A16 本机应用入口验收

任务为 [Issue #136](https://github.com/lgw2023/U-AETHERIA/issues/136)，实现与最终提交核对见 [PR #138](https://github.com/lgw2023/U-AETHERIA/pull/138)。独立工作树从 `8118fd22327e5dde3fa0b4e117af478b8f4cff7d` 创建。与 A15 合并点相比，基线已包含 #135 的九份美术文档。实际平台为 arm64 macOS 26.5.1，Python 3.12.13，Node v26.3.0，DSH 0.2.2-rc.5。

## 开发安装和数据

按[本机安装说明](../operations/macos-installation.md)一次准备，随后在 Finder 中打开个人应用程序目录下的 U-AETHERIA。Bootstrap 校验本机 ad-hoc 签名、依赖和包内文件。launcher、bridge、Core、迁移、Web 资源及预编译 Renderer 来自同一源码提交。项目锁定的 DSH、Python、Node 和经哈希核对的 DeepSeek 美术在包外。构建清单在 `Contents/Resources/build.json`。

「开始使用 · 本机连接」可以创建本机资料、启动原资料的 live Host，或明确附着指定 Host。Core 新资料报告 `unconfigured`，文字能力停用。角色、文字服务、会话和历史沿用 A10–A15 窗口。只有用户发送消息才进入相应业务流程。Finder 取得的凭据由当前 Host 实测，测试进程注入的合成值单独取证。

## 源码自审

- 单配置锁位于私有目录，重复启动只写入唤回信号。Host 继续持有自己的独占锁。自有路径核对新子进程和 Host 握手 PID，退出使用本次进程的管道。外部模式持有 socket 连接权。
- 每代 Renderer 有独立 bridge 租期、动作队列和事件代次。旧 bridge 关闭时排空在途写入。新实例从其 Core 目录对应的 UI 目录恢复绑定、草稿和原请求键。
- 冷启动核对发现快捷聊天输入原先只存在于 Renderer 内存。固定应用现在把输入和待核对的发送 ID 保存在该 Core、角色和会话的私有草稿中，从 Core 历史读取相同 operation 后清理已接收的输入。
- 首轮正常退出出现 Bootstrap 等待 AppKit 终止回调的问题。现场堆栈显示主队列仍在终止事件内部等待。修正后 Bootstrap 关闭专有管道，直接等待本次 launcher 退出并记录结果。
- 原生短测在外置 SSD 上首次打开实例锁时曾阻塞。Finder 路径改用内置卷上的私有合成目录、预先准备的依赖和签名应用，证据归档到 SSD。试验没有改动系统授权。
- 窗口几何预检查出主屏的前景窗口覆盖了测试位置。取证驱动只核对窗口编号、边界、图层和可见状态，在两扇被测窗口都无遮挡的显示器上核对实际赋图和同命令回执。测量期间持续关联 AppKit 事件、跟随读取、WindowServer 几何和所属进程资源。

## 验收记录

完整证据位于仓库外 `/Volumes/SSD1/.aetheria-a16`。当前处于专项验证阶段。最终结果以 PR 中的受验完整提交、四组退出码和证据索引核对。

## 复现

功能与常驻驱动使用一次准备的 `--instrumentation` 构建，控件动作进入同一个 AppKit 窗口和原业务方法。日常构建省略此开关。下列命令在仓库根运行，`QA_APP` 为测量用固定应用的绝对路径，`A16_OUT` 为仓库外私有空目录。Finder 测试应使用当前账户可直接访问的本机卷。

```sh
umask 077
. "$HOME/.venvs/u-aetheria-checks/bin/activate"
export PYTHONPATH="$PWD:$PWD/spikes/avatar"
for mode in A B C resident; do
  caffeinate -di python3 -B spikes/avatar/pet/local_app_acceptance.py \
    --app "$QA_APP" --mode "$mode" --output "$A16_OUT/$mode" \
    --core "$A16_OUT/$mode-db" --seconds 1800 || exit 1
done
for mode in lifecycle external repair budget pending; do
  caffeinate -di python3 -B spikes/avatar/pet/local_app_fault_acceptance.py \
    --app "$QA_APP" --mode "$mode" --output "$A16_OUT/$mode" || exit 1
done
python3 -B spikes/avatar/pet/local_app_fault_acceptance.py --app "$QA_APP" \
  --mode imported --output "$A16_OUT/imported" --seed "$A15_SYNTHETIC_DB"
python3 scripts/local_checks.py --output-parent "$A16_OUT/gates"
```
