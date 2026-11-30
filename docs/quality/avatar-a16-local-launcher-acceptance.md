# AVA-A16 本机应用入口验收

任务为 [Issue #136](https://github.com/lgw2023/U-AETHERIA/issues/136)，实现与最终提交核对见 [PR #138](https://github.com/lgw2023/U-AETHERIA/pull/138)。独立工作树从 `8118fd22327e5dde3fa0b4e117af478b8f4cff7d` 创建。与 A15 合并点相比，基线已包含 #135 的九份美术文档。实际平台为 arm64 macOS 26.5.1，Python 3.12.13，Node v26.3.0，DSH 0.2.2-rc.5。

## 开发安装和数据

按[本机安装说明](../operations/macos-installation.md)一次准备，随后在 Finder 中打开个人应用程序目录下的 U-AETHERIA。Bootstrap 校验本机 ad-hoc 签名、依赖和包内文件。launcher、bridge、Core、迁移、Web 资源及预编译 Renderer 来自同一源码提交。项目锁定的 DSH、Python、Node 和经哈希核对的 DeepSeek 美术在包外。构建清单在 `Contents/Resources/build.json`。

「开始使用 · 本机连接」可以创建本机资料、启动原资料的 live Host，或明确附着指定 Host。Core 新资料报告 `unconfigured`，文字能力停用。角色、文字服务、会话和历史沿用 A10–A15 窗口。只有用户发送消息才进入相应业务流程。Finder 取得的凭据由当前 Host 实测，测试进程注入的合成值单独取证。

## 源码自审

- 单配置锁位于私有目录，重复启动只写入唤回信号。Host 继续持有自己的独占锁。自有路径核对新子进程和 Host 握手 PID，退出使用本次进程的管道。外部模式持有 socket 连接权。
- 每代 Renderer 有独立 bridge 租期、动作队列和事件代次。旧 bridge 关闭时排空在途写入。新实例从其 Core 目录对应的 UI 目录恢复绑定、草稿和原请求键。
- 冷启动核对发现快捷聊天输入原先只存在于 Renderer 内存。固定应用现在把输入和待核对的发送 ID 保存在该 Core、角色和会话的私有草稿中，从 Core 历史读取相同 operation 后清理已接收的输入。
- 首轮正常退出出现 Bootstrap 等待 AppKit 终止回调的问题。现场堆栈显示主队列仍在终止事件内部等待。日常签名包通过系统退出事件复验时，又发现 EOF 回调和退出方法可能重入同一个 NSTask 等待。Bootstrap 现在关闭专有管道，由独立队列唯一等待 launcher，AppKit 取得退出结果后结束。
- 原生短测在外置 SSD 上首次打开实例锁时曾阻塞。Finder 路径改用内置卷上的私有合成目录、预先准备的依赖和签名应用，证据归档到 SSD。试验没有改动系统授权。
- 窗口几何预检查出主屏的前景窗口覆盖了测试位置。取证驱动只核对窗口编号、边界、图层和可见状态，在两扇被测窗口都无遮挡的显示器上核对实际赋图和同命令回执。测量期间持续关联 AppKit 事件、跟随读取、WindowServer 几何和所属进程资源。

## 验收记录

开发专项在签名应用快照 `67b6b2923f390c2e436b7eaaa9adad956f685114` 上得到以下结果。三条路径使用不同的空资料域，打开应用、进入业务窗口、配置和冷启动恢复的 Provider 请求与聊天准入增量均为 0。

| 路径 | 凭据与操作 | 实际结果 |
| --- | --- | --- |
| A | LaunchServices 打开，自有 live Host 无凭据。建角、建会话、离线核对服务后关闭设置。 | Host 报告未配置、凭据不可用。尝试发送后保留中文草稿，再开恢复同一绑定。HTTP 0，准入 0。 |
| B | LaunchServices 打开，明确连接已持有合成凭据的外部 Host。 | 两轮显式聊天产生 2 次 loopback HTTP、2 次准入和 2 份原生赋图回执。额度耗尽可见，重开保留历史、草稿和 grant。退出后原 Host PID 继续提供服务。 |
| C | 同一 Bootstrap 入口，自有 Host 只从测试进程环境取得合成凭据。 | 两轮、2 次 HTTP、2 次准入。正常退出清理自有链路。随后用 Finder 空凭据环境重开同一资料，Host 报告缺少凭据，额度及 grant 保持原值。 |

生命周期专项在同一配置并发启动四个副本，已有实例被唤回，Host 和 Renderer 各一套。单独中断 Renderer、Core、launcher 后核对了替换身份与旧进程退出。将先前记录为自有的目录交给独立 Host 后，应用要求显式附着，应用退出时外部生成仍在运行，在原回合内完成。

补充专项使用 `e7d2daf67c0787ade4c8e5a40797c7ecbc7d501c` 的只读签名应用。连续三次中断 Renderer 后监督停止，所属 Host、Core 全部退出。缺 Python、Node、DSH、版本不符和资源签名不符五个副本均显示原生修复信息。打开 A15 合成数据库副本，核对八张表内容摘要，包含 2 个角色、38 个会话、43 项历史和 65 条会话操作回执。另一次冷启动保留 Unknown 的原 operation、turn 和 attempt，使用「继续新建」取回 A15 原请求键对应的会话，HTTP 和准入各保持 1。

Core 的 identity、context、cognitive、live、live_persona、lifecycle、reconciliation 七组集成回归在运行代码提交 `5aec01398579a6344a580926211fe3ba093400a9` 各退出 0。A7、A9、A12 原试航资料采用只读核对，用量基线依次为 2/2、3/3、3/3。

### 连续可见与最终提交

每次正式测量单独预检两轮赋图和同命令回执。在其中一段，前 51 个窗口与资源样本覆盖 1501.995 秒，随后 WindowServer 检出前景窗口覆盖桌宠全部边界。该段在仓库外单独归档，计时从下一次成功预检重新开始。历史 20.60 GB 告警仍缺同期进程构成。

2026-11-30，项目负责人将本次 A16 合并验收的连续时长调整为 600 秒。两轮赋图与同命令回执通过后开始计时，沿用逐样本两窗几何、跟随增长、进程资源和正常退出检查。受验提交、签名包身份、实测起止、复用证据对应的 SHA、四组退出码及合并结果登记在 [PR #138](https://github.com/lgw2023/U-AETHERIA/pull/138)。本机证据根为 `/Volumes/SSD1/.aetheria-a16`，以下索引供逐项复核。

| 记录 | 内容 |
| --- | --- |
| `final-production.json`、`final-qa.json` | 每个包的 SHA、模式、签名、Renderer 与全部文件摘要 |
| `accepted/` | 最终固定应用的 A/B/C、故障、重开及常驻资料。常驻目录的 `audited.json` 关联两窗、全部进程 CPU/RSS、跟随读取、计时器、退出及资源保护结果 |
| `native-regressions.json`、`native-runs/` | A3–A15 专项的命令、受验 SHA、Renderer 实际二进制摘要、退出和残留 |
| `core-final/core-integration.json`、`final-gate/run.json` | 七组 Core 专项及最终干净提交门禁，门禁四组明细位于其引用的 summary |
| `trials-baseline.json`、`trials-after.json` | 原试航配置摘要、停用状态和准入用量 |

## 复现

功能与常驻驱动使用一次准备的 `--instrumentation` 构建，控件动作进入同一个 AppKit 窗口和原业务方法。日常构建省略此开关。下列命令在仓库根运行，`QA_APP` 为测量用固定应用的绝对路径，`A16_OUT` 为仓库外私有空目录。Finder 测试应使用当前账户可直接访问的本机卷。

```sh
umask 077
. "$HOME/.venvs/u-aetheria-checks/bin/activate"
export PYTHONPATH="$PWD:$PWD/spikes/avatar"
for mode in A B C resident; do
  caffeinate -di python3 -B spikes/avatar/pet/local_app_acceptance.py \
    --app "$QA_APP" --mode "$mode" --output "$A16_OUT/$mode" \
    --core "$A16_OUT/$mode-db" --seconds 600 || exit 1
done
for mode in lifecycle external repair budget pending; do
  caffeinate -di python3 -B spikes/avatar/pet/local_app_fault_acceptance.py \
    --app "$QA_APP" --mode "$mode" --output "$A16_OUT/$mode" || exit 1
done
python3 -B spikes/avatar/pet/local_app_fault_acceptance.py --app "$QA_APP" \
  --mode imported --output "$A16_OUT/imported" --seed "$A15_SYNTHETIC_DB"
python3 scripts/local_checks.py --output-parent "$A16_OUT/gates"
```
