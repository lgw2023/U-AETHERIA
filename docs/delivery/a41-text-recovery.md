# A41 文字执行与同库回退

正常安装包从干净提交使用 `spikes/avatar/local_app/prepare.py` 准备。同一构建生成普通应用和独立 `*-Recovery.app`。两者都包含锁定的 npm 清单和可回读的运行时身份。准备时使用仓库 `m0/runtime/package-lock.json` 安装依赖。随同发布保管两个包、声明的 Python/Node/DSH 安装及其第三方许可。保留独立的原 A40 包及其启动环境。

应用的 `route_ready` 表示当前 Core 可以接受普通文字。仅首次合格输入触发按需 Worker，`text_worker_ready` 表示 Worker 已装载公开 SDK 且凭据来源检查通过。服务鉴权以实际回合的 HTTP 与流结果为准。兼容字段 `runtime` 继续服务原客户端，`dsh_pid` 仍能报告当前文字执行子进程的 PID。健康空闲 Worker 最多保留 60 秒，之后按需重建。取消、服务变更、应用退出与丢失交接确认均会退役对应 Worker。

当普通文字空闲时，完整 DSH 的专用记忆、反思和陪伴任务仍可在原来的 SQLite 交接事务中写一次 `sent_at`。Core 只识别当前受管理 attempt 的送出标记。普通文字交接前仍会重新核对权限、路由、数据库身份和作用域。

## 离线结算和回退

1. 确认选中的资料目录和实际运行实例，关闭对应应用及其 Host。资料目录下的 `host.lock` 和 `core.lock` 必须都可独占获取。备份已停止的完整资料和原 A40 包。
2. 对照发布记录的提交、tree 和 CDHash，用 `codesign --verify --deep --strict` 核对恢复包。运行恢复命令并保留 JSON 回执。

   ```sh
   "/path/to/U-AETHERIA-Recovery.app/Contents/MacOS/AetheriaRecovery" --state "/path/to/profile"
   ```

3. 核对 schema 25、Owner、预算和保留的 Unknown。恢复包从当前资料和非秘密凭据代次取得权限依据，不打开钥匙串。缺失、过期或已轮换代次的文字凭据保留 Unknown。恢复中断时重复执行同一命令。
4. 从原 A40 包打开同一资料。核对升级前后的历史、记忆及授权，也核对 Unknown operation 的原始回执。保留此次资料的恢复后补充备份。原 A40 直接冷读只支持其 DSH 日志。

## 原始证据与留存

每个普通文字 session 使用独立的私有文件名，单份 request 至多 64 KiB、response 元数据至多 4 KiB、SSE 至多 1 MiB。错误响应体单份至多 64 KiB。终态标记写入原文件字节长度和增量 SHA-256，并与 SQLite 内的一次许可绑定。原始文件与目录先同步，终态标记原子发布和目录同步完成后才通知 Core。Core 核验原字节后在同一 Store 事务记录终态、历史、工具失败及认知机会。进程故障与真实物理断电分别记录。

默认留存原始见证及标记。未结算记录、合法 Unknown 及仍需回退或审阅的证据必须留存。离线维护只可回收已经从权威 Store 确认结算、完成必要归档的同一 session 的见证和标记。清理后的历史从 Store 回读。磁盘预算按保留的授权代次和实际使用量计算，一次授权最多 64 次调用。
