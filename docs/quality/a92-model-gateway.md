# A92 统一模型传输的验收与回退

起点为 A91 的 PR-1 提交 `ac8f9fe95ae44026dec6ec93554e90c4ba7e25cc`。本次只处理推理传输、取消、发送记账和冷恢复夹具。开放中文基线、模型提示、语义裁决、存储结构与角色权限保持原样。

## 运行边界

只有在启动 Core 前显式设置 `AETHERIA_UNIFIED_GATEWAY=1` 才会启用。移除变量或设为 `0` 后重启即可回退，同库保留已花费的额度。切换前让在途请求自然结束或取消，已经记账且结果未知的操作不会自动重发。默认路径仍保留旧的独立 SDK 和专用写入观察逻辑。

| 路径 | 开启后 | 权限与结果 |
| --- | --- | --- |
| 前台聊天 | 在统一取消表登记真实 attempt ID，沿用每个 Core 的 TextWorker | 原始会话轮换、350 ms 单次交接、SHA-256 见证、恢复和结算逻辑不变 |
| 选段记忆、人格反思、持续发现与主动生成 | Core 内的异步 HTTP，按完整绑定摘要和 URL 区分连接 | 只提交已核准的系统指令和输入，沿用原有解析与写入前复核 |
| 全文发现 | 在该任务上下文中借用同一连接池 | 保留独立的接收方、密钥来源、模型参数、响应身份和存储策略核验 |

聊天优先级不变。入队后驱动仍先停止后台工作。网关按身份取消请求，业务层保留是否可写候选、发布消息、接受回执的最终决定。没有为未来的意图分类或摘要任务预授出站权限。

后台在连接准备后，由原 Core 连接执行 `BEGIN IMMEDIATE`，重读授权、版本、来源及当前状态。只允许原尝试在允许的状态且 `sent_at IS NULL` 时更新一行。检查失败回滚。提交后再次检查原时间窗，随后同步写入套接字，中间不让出事件循环，数据库事务不跨网络等待。若提交后进程退出、窗口过期或写入失败，已占用的额度保留。`sent_at` 只代表本地发送承诺，远端实际收到多少需独立核对。关掉网关时仍按旧协议运行。

连接池最多缓存四条空闲连接，每个绑定至多一条。请求独占连接，取消和传输中断关闭对应连接。只接受 HTTPS 与本机回环测试地址，不跟随重定向，不自动重试。Messages 正文上限 64 KiB，全文发现 128 KiB。只支持受限的 HTTP/1.1 定长、标准分块及关闭分隔响应，拒绝模糊长度、分块扩展和尾部字段。SSE 仅投影公开文本，复用已有完整流验证。回环服务使用关闭分隔，长连接复用另用 HTTP/1.1 夹具验证。

## 复现

在仓库根目录使用 Python 3.12、固定版本 Node 和已安装的 DSH，设置 `DSH` 为 CLI 的绝对文件路径。所有请求只用合成回环或内存模拟。输出使用 SSD1 全新目录。

```sh
umask 077
out="$(mktemp -d /Volumes/SSD1/a92-check.XXXXXX)"
export TMPDIR="$out" PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.
unset AETHERIA_UNIFIED_GATEWAY
python3 scripts/local_checks.py --output-parent "$out"
python3 -Bm m0.tests.proactive_generation_races --dsh "$DSH" --output "$out/legacy.jsonl"
python3 -Bm m0.tests.proactive_generation_cold --dsh "$DSH" --output "$out/legacy-cold.json"
python3 -B m0/tests/eval_open_zh_runner.py --offline --output "$out/off"
export AETHERIA_UNIFIED_GATEWAY=1
python3 -Bm unittest discover -s m0/tests -v
python3 -Bm m0.tests.model_gateway_integration --dsh "$DSH" --races --output "$out/races.jsonl"
python3 -Bm m0.tests.model_gateway_integration --dsh "$DSH" --seconds 1800 --output "$out/resident.jsonl"
python3 -Bm m0.tests.proactive_generation_cold --dsh "$DSH" --output "$out/new-cold.json"
python3 -B m0/tests/eval_open_zh_runner.py --offline --output "$out/on"
diff -ru "$out/off" "$out/on"
```

常驻脚本要求 50 轮对话始终使用同一个工作进程，后台 SDK 启动次数为零，持续发现 3 次，主动生成 5 次，实际收包与账本一致，结束后进程与临时库清理。省略时长参数可做快测，受十分钟间隔限制只触发一次持续发现。两种时长均不能替代用户端桌宠、真实服务或网络质量测试。

旧竞态脚本在 SDK 的 admit 回调处暂停。开启网关时这些回调不再执行，改由新脚本在传输边界注入撤权、延迟、重复调用和漂移。独立取消测试把两个仅限测试的回环请求和真实 SDK 聊天同时挂起，不改变产品中的前台优先策略。

冷恢复夹具仅在 Host 停止后取得独占 `core.lock`，再预设下一次到期时间。保留原始超时、Core 和 Host 分别中断、恢复授权、唯一认领和四阶段显示回执等断言。两次已发送的中断均须保持 unknown，第三次才能显示。开发期的失败与最终提交实测分开保存在本机。
