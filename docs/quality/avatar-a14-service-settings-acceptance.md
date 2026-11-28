# AVA-A14 原生文字服务设置验收

本机专项在 macOS 26.5.1 arm64 上运行，使用 Xcode 26.6、Python 3.12.13、固定 DSH 0.2.2-rc.5、合成桌宠和两个仅监听 127.0.0.1 的 Messages 接收端。工程基线为 `860badfa4aa1ed76aeb9978c120b633a0e0965cb`。正式常驻受验源码为 `7f55f2a422f35b15b13ee7473a16527224a4b312`。各独立短测的 SHA、起止及退出码见仓库外索引，最终干净门禁及合并 SHA 见 [PR #121](https://github.com/lgw2023/U-AETHERIA/pull/121)。

## 操作与实际请求

在快捷聊天打开“文字服务…”，可先完成当前 Host 的配置再创建角色和会话。重复打开聚焦同一窗口。使用 AppKit 文本输入、独立的记忆和人格复选框保存非密钥草稿，离线核对接收方、模型、发送类别及额度，再明确启用或应用修改。停用和应用都会撤销旧队列与生成。窗口将原操作回执与当前状态分别展示。重新读取可查看另一客户端的修改。

首次配置从没有路由文件的 live Host 开始。测试凭据只注入所属 Host，Renderer 进程环境没有该变量。固定模型为 `a14-fixture`，单次输出上限为 180 tokens。以下每一行都核对了原生设置、回合依据、Core 上下文记录和接收端实际 HTTP 正文。基础类别为当前输入、角色身份、近期对话。A7 使用既有基础上下文，其余三种组合另外核对认知 Manifest。各次 Messages 请求的工具清单为空。

| 配置 | 实际 POST 地址 | 记忆 | 人格 | 本次提交前已用 / 授权次数 |
| --- | --- | --- | --- | --- |
| A7 | `http://127.0.0.1:55740/v1/messages` | 关 | 关 | 1 / 3 |
| A9 | `http://127.0.0.1:55741/v1/messages` | 开 | 关 | 0 / 3 |
| Persona | `http://127.0.0.1:55741/v1/messages` | 关 | 开 | 0 / 3 |
| Memory+Persona | `http://127.0.0.1:55741/v1/messages` | 开 | 开 | 0 / 3 |
| 回切 A7 | `http://127.0.0.1:55740/v1/messages` | 关 | 关 | 2 / 3 |

功能矩阵中 A、B 各收到 3 次显式聊天。A 包含准备已批准记忆的那次聊天。A→B→A 后仍可读取旧回合最初的接收方和 grant。回切到最初的 A7 配置时已用 2 次，第三次提交后剩余 0。停用、重新启用、重启及重放操作均沿用 live_admissions。离线核对、窗口打开、应用、停用和恢复回执的推理与模型列表查询增量均为 0。

## 自审、并发与故障恢复

Core 是设置写入方。自审从快捷聊天入口追到 bridge、Host 的字段过滤、Core 的作用域和 revision 校验、SQLite 迁移 011、原子文件发布及 DSH 清理。旧适配器释放期间收到取消时，Core 会等待其子进程退出再建立下一条运行路径。旧 grant 的 Unknown 对账按原会话、消息和回合身份读取。凭据值只由拥有启动环境的 Host/Core 提供给所属 DSH。

| 场景 | 实测结果 |
| --- | --- |
| 窗口和本地管理 | 无绑定可打开，中文通过 NSTextField 的 field editor 输入，保存、关窗重开后可继续。mock、dsh 和上一版 live Host 显示实际模式。旧版 Host 提示服务详情不可读取。停用时仍可读取角色记忆与人格。 |
| 凭据 | 在 55 份结构化回执、窗口投影和运行记录中，合成凭据值出现 0 次。启动环境有引用时可用。不存在的引用显示 credential_missing。隔离 DSH 的凭据库遮蔽该引用时显示 credential_source_mismatch。DSH ready 只表示本机运行时就绪。 |
| 竞争与持久回执 | 双次派发/恢复相同键得到原结果，异载荷或异方法被拒。过期 revision 与外部改文件均保留草稿。丢失启用回执后由另一客户端停用，再次打开窗口展示原操作已应用、当前已停用。冲突拒绝的原键也保留首次结果。 |
| 队列与前缀 | 可见流式、已排队和 A8 前缀读取在途时停用。两个已准入回合均取消，迟到前缀被撤下，回切时仍计 2 次。正常切换的 Host 崩溃重试数为 0。 |
| Unknown 与进程恢复 | 结束专属 DSH 后产生 Unknown。隔离原 grant 目录，切换接收方、切回、冷启动 Core 后仍保留 Unknown。恢复目录及 Host/Renderer 后，原 operation、turn、attempt、消息和路由身份一致。最终回合状态为 `unknown`。两接收端分别收到 1 和 0 次聊天。 |
| 配置与 SQLite 故障 | 注入临时文件创建、原子替换、写入操作记录、终局回执、凭据来源和运行时启动故障。文件已写但运行时未就绪时保持不可发送。迁移 010→011 验证原 Owner 和外键，故障时回滚到旧版本。 |

独立的 AppKit 双击短测只送达一次启用操作。首次响应丢失、另一客户端停用后，重启 Host 和 Renderer，原键恢复首次启用回执，窗口显示当前已停用。新增准入及 HTTP 请求均为 0。

五段真实 Core 进程退出使用独立私有目录。写入操作记录前退出，原键可首次执行。记录已提交、文件尚未发布时退出，恢复后记录失败。发布文件后、运行时已就绪但回执尚未写入、回执已写但响应丢失这三个位置，均恢复同一键的已应用结果。五段推理、模型发现和新增准入均为 0。

## 连续可见常驻

上海时间 2026-11-28T12:09:57.232909+08:00 至 2026-11-28T12:39:59.078968+08:00，单调时钟 **1801.877 秒**。Renderer PID 34677，桌宠窗口 24022，文字服务窗口 24035。预检记录当前 Space、可见性与无遮挡状态，实际赋图摘要与 Core 回执使用同一命令 `1bcce934d43ec212bb28457aede66ebd6dd92e0f3ad19be35ef13ab6446e4565`。

共 56 组时间、窗口和资源关联样本，跟随读取从 56 增至 7246，每次采样至少增加 128。文字服务窗在空闲期的专用请求增量为 0，设置和跟随并发峰值分别为 1、1。缓存稳定在图像 2、表情 8，总计 59 条可见窗口记录，trace 丢失 0。正常退出码 0，退出计时器 0，采样和进程树跟踪均完成所属进程清理核查。

| 进程 | CPU 中位 / 峰值（%） | RSS 中位 / 峰值（MiB） |
| --- | --- | --- |
| host | 0.40 / 1.00 | 13.97 / 16.86 |
| core | 0.70 / 1.60 | 16.73 / 20.44 |
| dsh | 0.00 / 0.00 | 4.52 / 228.39 |
| renderer | 2.30 / 4.70 | 39.08 / 62.53 |

开发期间的 5 秒短测、修改回执逻辑前主动终止的段与诊断运行均单独归档。旧版 Renderer 另有完整可见 1803.043 秒的记录。复核 mock 与旧 Host 的提示后修正文案，并在上方提交重做常驻和全部适用 AppKit 短测。首次正式测量虽然达到 1801.015 秒，事件序号 253、272、300 显示 Space 切换时桌宠被遮挡，整段未计入通过记录。正式记录只采用上方一次连续测量。Core 非 GUI 回归使用各自私有状态目录；原生窗口专项串行。

## 回归与证据位置

代码相比 A13 受验提交 `fbedc9075493b0b51ce0bf018ee3b658d8bd9d2f` 涉及 Core、DSH 适配器、bridge 和 Renderer。A3–A13 适用原生短测全部在本轮执行。A3 快捷聊天、A4 回执、A5 记忆、A6 上下文、A7 本机文字、A8 连续前缀及 transport、A9 已批准记忆、A10 两种编辑路由、A11 四种人格模式、A12 四路由及两种前缀交错与 loopback rehearsal、A13 四项生命周期场景均通过。Core identity、cognitive、live、live_persona、lifecycle、单元回归及 Node transport/reconciliation 通过。Core 单元组执行 111 项，聊天 bridge 执行 13 项。复用的非 GUI 专项逐项核对了其 Core、Host、bridge 和 transport 受验源码；索引同时列出原 SHA 与完整文件差异。A13 的通过记录复用数为 0。

在系统数据卷写满期间，部分原生构建因临时文件创建失败而退出，部分固定 DSH 启动超时。保留各次退出记录；后续短测使用 SSD 私有临时目录。替换失败专项还修正了一条断言，分别核对磁盘与生效路由不一致、原操作失败原因和当前发送资格。仓库外 offssd.py 只改夹具临时目录和构建脚本的 POSIX shell 选择，按原参数重新构建并运行同一源码。

并行美术 #119、#125 与 #127 已进入最终分支。#127 的时序预览及其原生美术样本分别由最终提交的 art-preview 和 native-workshop 门禁覆盖。仓库外证据根目录为 `/Volumes/SSD1/.codex/avatar-a14-120-evidence`。仓库仅保存本报告及复现代码。

| 仓库外索引 | 内容 |
| --- | --- |
| `final/index.json` | 逐项源码 SHA、起止、实际退出码、清理、复用核对及最终干净门禁 |
| `final/n-functional-1/`、`final/n-races-1/`、`final/n-recovery-1/`、`final/n-relaunch-pending-1/` | 原生控件、HTTP/Manifest/回合依据、冲突、冷重开和本地管理 |
| `final/crash-points/` | 五个进程中断位置、原回执、当前状态与请求计数 |
| `final/visible-4/preflight.json`、`resources.jsonl`、`settings-samples.json`、`window-links.json`、`native.jsonl` | 计时前回执、逐样本窗口关联、idle 请求统计及退出记录 |
| `final/n-a*-run.json`、`final/core-*-run.json`、`final/gates/` | A3–A13、Core 回归、最终四组门禁日志与 summary |
| `trials-before.json`、`final/trials-after.json` | A7/A9/A12 既有试航配置字节摘要、disabled 状态及原准入记录 |

本包使用真实 AppKit、本机 HTTP 和固定 DSH。外部供应商鉴权和推理均未实测，真实 Provider 新增请求为 0。既有实际试航配置保持 disabled，A7、A9、A12 分别已用 2/2、3/3、3/3。公共跨平台契约保持 Proposed。

## 本机复现

从仓库根运行。将 A14_OUT 指向仓库外的私有短路径，A13_CHECKOUT 指向上版 Host 的只读源码工作树，每次运行使用新的输出和状态目录。

```sh
umask 077
mkdir -p "$A14_OUT"
export PYTHONPATH="$PWD:$PWD/spikes/avatar"
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
python3.12 -Bm unittest -v m0.tests.test_service_settings
for mode in functional races resident; do
  caffeinate -di python3.12 -B spikes/avatar/pet/service_settings_acceptance.py --mode "$mode" --dsh "$DSH" --output "$A14_OUT/$mode" --core "$A14_OUT/$mode-db" || exit 1
done
caffeinate -di python3.12 -B spikes/avatar/pet/service_recovery_acceptance.py --dsh "$DSH" --old-host "$A13_CHECKOUT" --output "$A14_OUT/recovery"
python3 scripts/local_checks.py
```
