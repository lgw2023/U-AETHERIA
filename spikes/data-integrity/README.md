# SQLite 一致性检查、可验证备份与隔离恢复演练（D01 Spike）

本目录是独立轻量 spike，仅使用 Python 3 标准库和 SQLite 自带的在线备份接口。所有仓库改动都限定在 `spikes/data-integrity/`，不接入应用运行时，不改变应用 schema、记忆策略或任何现有数据。

## 安全边界

- **只操作工具自己生成的临时合成库**：工作区固定创建在 `spikes/data-integrity/.runtime/ws-*` 下（与本仓库同盘的 SSD1 卷），正常结束后自动删除。
- **CLI 没有任何数据库或目录路径参数**：只提供 `drill` 与 `test` 两个子命令，不能把日常数据库或任意外部数据库传给命令行。
- **来源校验**：`source/source.sqlite3` 内含与 `workspace.json` 一致的随机 nonce 和合成格式标记；工作区清单、目录、文件均拒绝符号链接、硬链接别名和工作区外路径。校验不通过的数据库不会被当作合成库继续处理。
- **恢复目标隔离**：恢复目标只能是当前工作区 `restore/` 的直接子文件；拒绝覆盖原库、已有目标、路径别名、符号链接、硬链接以及 `-wal`/`-shm`/`-journal` 残留。
- **工作区变更串行化**：同一工作区的备份、恢复、暂存清理和工作区清理通过根目录 `.lock` 上的非阻塞独占 `flock` 串行化；活跃操作期间其他进程立即收到 `WorkspaceBusyError`，不会清理或覆盖活跃暂存。
- 不搜索、不探测、不读取任何真实库、日用数据库或私有数据；测试只使用本工具生成的临时合成库。

## 文件清单

| 文件 | 用途 |
| --- | --- |
| `integrity_drill.py` | 合成库生成、一致性检查、在线备份与摘要、备份校验、隔离恢复、演练与测试入口 |
| `test_integrity_drill.py` | 18 个专项单元测试（正常、WAL、损坏、截断、外键、篡改、中断/硬杀、覆盖拒绝、隔离恢复、来源守卫、并发同名校验、SQLite 忙锁、发布后中断、CLI） |
| `README.md` | 本文档 |
| `.gitignore` | 忽略 `.runtime/` 与 `__pycache__/` 等生成物 |

## 一条命令执行

在仓库工作树根目录执行：

```bash
python3 -B spikes/data-integrity/integrity_drill.py drill
python3 -B spikes/data-integrity/integrity_drill.py test
```

也可直接运行测试文件（同样建议加 `-B`）：

```bash
python3 -B spikes/data-integrity/test_integrity_drill.py
```

`-B`（或环境变量 `PYTHONDONTWRITEBYTECODE=1`）用于禁止生成 `__pycache__`。两条命令都可重复执行，运行结束会清理本次工作区；若 `.runtime/` 已空也会一并删除。

需要按 Python 版本复验并开启警告即错误时，使用：

```bash
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/integrity_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3.12 -B -W error spikes/data-integrity/integrity_drill.py drill
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/integrity_drill.py test
PYTHONDONTWRITEBYTECODE=1 python3 -B -W error spikes/data-integrity/integrity_drill.py drill
```

退出码：

- `drill` 全部场景符合预期返回 `0`；任一验收不变量失败返回 `1`，并输出 `status: "failed"` 的 JSON 报告。
- `test` 所有测试通过返回 `0`；有失败或错误返回 `1`。

`drill` 输出 JSON 报告，包含以下场景：

| 场景 | 验收内容 |
| --- | --- |
| `normal` | 普通合成库检查通过；备份校验通过；恢复到独立新位置并复核行数、nonce、摘要；原库与备份字节保持不变 |
| `wal` | WAL 中已提交但未 checkpoint 的 1001/1002 行进入备份；未提交的 9999 行不进入备份/恢复结果；WAL 源文件在备份恢复期间字节不变 |
| `corrupt` | 保持长度的页损坏被 `integrity_check` 检出；备份被拒绝；不发布任何备份；损坏源不被工具改动 |
| `truncated` | 截断库被检出；备份被拒绝；不发布任何备份；截断源不被工具改动 |
| `foreign_key` | `integrity_check` 为 `ok` 时，`foreign_key_check` 检出孤儿行；备份被拒绝；不发布结果 |
| `interrupted` | 注入备份中断和恢复中断后，不发布目标、不留暂存项、原库与已有备份不变，之后恢复可成功 |
| `overwrite_refusal` | 拒绝覆盖原库、已有目标、符号链接、硬链接、遗留 sidecar、恢复目录外路径、符号链接父目录和已有备份；原库/已有文件不变 |
| `concurrent_backup` | 两个独立子进程竞争同名备份：胜者在场时另一方因 `WorkspaceBusyError` 被拒绝，`cleanup_staging()` 同样被拒绝且活跃暂存保留；胜者发布后同名校验仍拒绝覆盖 |
| `concurrent_restore` | 两个独立子进程竞争同一恢复目标：仅一个成功发布，另一方被 `WorkspaceBusyError` 拒绝；目标已存在后的再次恢复被拒绝，活跃暂存不被清理 |
| `sqlite_busy` | 另一连接持有 `BEGIN EXCLUSIVE` 时，在线备份在限定时间内以 `SqliteBusyError` 失败，不发布、不残留、源库与已有备份不变；释放锁后重试成功 |
| `post_publish_interrupt` | 子进程在备份发布后与恢复 `os.link` 成功到删除临时硬链接之间执行 `os._exit`；重新打开工作区后清理可识别残留、重复清理无害，目标内容/摘要/链接数、源与已有备份均正确 |

函数层失败语义：

- 一致性失败：`check_database()` 返回 `CheckResult(ok=False, ...)`，不误报成功；若数据库来源/路径安全校验不通过则抛出 `SafetyError`。
- 备份/恢复/来源/覆盖失败：分别抛出 `VerificationError`、`SafetyError`、`WorkspaceBusyError`、`SqliteBusyError` 或 `DrillInterrupted`（均继承自 `DrillError`）；失败调用不会发布可用结果。
- 备份校验：`verify_backup()` 返回 `BackupVerification(ok=False, errors=[...])`，不误报成功。

## 实现要点

### 1. 一致性与 WAL

- 以 SQLite URI `mode=ro` 只读打开数据库，执行：
  - `PRAGMA integrity_check`，仅当结果恰为单行 `ok` 时通过；
  - `PRAGMA foreign_key_check`，仅当结果为空时通过；
  - 任一 `sqlite3.Error`、多行错误结果或外键违例都判定失败。
- 只读打开不会写入源数据库；测试对比源库（及 WAL 场景下的 `source.sqlite3-wal`）前后 SHA-256。
- WAL 场景由 `WalWriteSession` 构造：
  - 设置 `journal_mode=WAL`、`wal_autocheckpoint=0`，提交基础数据和 1001/1002 两行后保持连接打开，使已提交内容留在未 checkpoint 的 WAL 中；
  - 第二个连接执行 `BEGIN IMMEDIATE` 写入 9999 行但不提交，并保持事务打开。
- 备份使用 SQLite 在线备份接口（Python `sqlite3.Connection.backup`，逐页复制 `pages=1`）从只读快照复制：已提交 WAL 内容进入目标，未提交事务被排除，不依赖直接拷贝主库文件。
- 目标备份在暂存区用 `PRAGMA journal_mode=DELETE` 归一化为自包含单文件，避免备份文件依赖 `-wal`/`-shm`；校验时拒绝备份目录中的额外 sidecar 文件。

### 2. 可验证备份与发布边界

1. 预检源库（一致性 + 外键 + 合成来源）；失败直接拒绝，不创建暂存结果。
2. 在工作区 `backups/.staging-backup-<随机>/` 中通过在线备份 API 写入 `backup.sqlite3`，归一化日志模式为 `DELETE`。
3. 对暂存库重新以只读方式执行 `integrity_check`、`foreign_key_check`、合成来源/数据摘要计算，并计算文件大小与 SHA-256。
4. 写入 `backup.json`，对文件和目录执行 `fsync`；再对整个暂存目录执行完整备份校验（固定只允许 `backup.sqlite3` 与 `backup.json` 两项、校验元数据、大小、SHA-256、一致性、外键、合成摘要、页信息）。
5. 确认最终 `backups/<name>/` 不存在后，用同文件系统 `os.rename` 原子发布，并对父目录 `fsync`；发布后再校验一次，失败则只清理刚发布的目录并报错。
6. 已存在的备份目标（目录、文件、符号链接）一律拒绝覆盖。

`backup.json` 的必要元信息（示例）：

```json
{
  "format": "u-aetheria-sqlite-drill-backup",
  "format_version": 1,
  "synthetic_only": true,
  "created_at": "2025-01-01T00:00:00Z",
  "workspace_id": "<32位十六进制工作区ID>",
  "nonce": "<32位十六进制合成nonce>",
  "database_file": "backup.sqlite3",
  "database_size_bytes": 12288,
  "digest_algorithm": "sha256",
  "sha256": "<backup.sqlite3 的 SHA-256>",
  "page_size": 1024,
  "page_count": 12,
  "sqlite_user_version": 1,
  "integrity_check": "ok",
  "foreign_key_check": "ok",
  "synthetic_summary": {
    "format": "u-aetheria-sqlite-drill-synthetic-v1",
    "nonce": "<同 nonce>",
    "row_counts": {"drill_meta": 3, "parents": 3, "children": 40},
    "dataset_sha256": "<规范排序后的合成数据摘要>",
    "sqlite_user_version": 1
  },
  "source": {
    "synthetic": true,
    "journal_mode": "delete",
    "backup_api": "sqlite3.Connection.backup (SQLite Online Backup API)"
  }
}
```

独立校验摘要：对备份目录中的 `backup.sqlite3` 计算 SHA-256，与 `backup.json` 的 `sha256`、`database_size_bytes` 对比；任何文件字节改动、截断、附加 WAL 文件、元数据摘要或合成摘要字段不一致、SQLite 一致性/外键失败都会使 `verify_backup()` 返回失败，`restore_backup()` 随之拒绝恢复。干净备份重复校验保持成功，避免误报。

### 3. 隔离恢复

1. 先完整校验来源备份，失败立即拒绝。
2. 将备份逐字节复制到 `restore/.staging-restore-<随机>.partial`（独占创建、边复制边计算 SHA-256、`fsync`）。
3. 对暂存副本只读复核：文件大小/摘要、`integrity_check`、`foreign_key_check`、合成来源、合成数据摘要、页信息与元数据一致。
4. 再次校验目标安全条件，用 `os.link(staging, target)` 将已校验文件以**不覆盖**方式原子发布到目标文件名，然后删除暂存链接并对目录 `fsync`；`os.link` 在目标已存在时失败，不会覆盖。
5. 发布后通过公共只读检查入口再次执行一致性与外键检查、合成数据摘要和整文件摘要/大小校验，并确认无 `-wal`/`-shm`/`-journal` sidecar；若发布后复核异常，只删除本次刚发布的目标并报错。

默认恢复目标为 `restore/restored-<12位随机十六进制>.sqlite3`；重复恢复会得到彼此独立的新文件（不同 inode、无共享硬链接）。

恢复安全拒绝规则（抛出 `SafetyError`）：

- 目标为源库路径，或经 `..`、符号链接真实路径、`samefile` 判定为源库别名；
- 目标已存在（普通文件、目录、硬链接、有效/悬空符号链接）；
- 目标对应 `-wal`、`-shm` 或 `-journal` sidecar 残留存在（即使目标本身不存在）；
- 目标父目录不是工作区 `restore/`（包括工作区外路径、符号链接父目录、嵌套目录）；
- 目标文件名不是简单的 `*.sqlite3` 名称；
- 任何已有备份目标被再次写入。

### 4. 中断边界与清理策略

**备份边界**：最终目录 `backups/<name>/` 只在暂存目录完整校验并 `fsync` 后，通过一次 `os.rename` 出现。

- 发布前中断/异常/硬杀：最终目录不存在，源库与已有备份不变；隐藏暂存目录 `.staging-backup-*` 不视为可用备份。
- 进程内异常：`finally` 立即删除本次暂存目录。
- 硬杀（如 `os._exit`/SIGKILL）：可能残留 `.staging-backup-*`；后续调用 `Workspace.cleanup_staging()` 或工作区清理会删除它，之后可正常重试备份。不会误把残留当作备份。
- 发布后、`os.rename` 与目录 `fsync` 之后：备份已是完整校验结果；真实子进程在 `_after_publish_hook` 用 `os._exit(91)` 中断后，重新打开工作区仍能通过 `verify_backup()`，重复 `cleanup_staging()` 不删除任何已发布文件，同名校验继续拒绝覆盖。

**恢复边界**：目标文件只在暂存副本完整校验后，通过 `os.link` 一次出现。

- 发布前中断/异常/硬杀：目标文件不存在，源库、备份和已有恢复目标不变；最多残留隐藏 `.staging-restore-*.partial` 文件（非可用数据库）。
- 进程内异常：`finally` 删除本次暂存文件。
- 硬杀：可能残留 `.staging-restore-*.partial`，由 `cleanup_staging()`/工作区清理删除，之后可重试恢复。
- 发布后、删除暂存链接前硬杀：真实子进程在 `_after_publish_hook` 用 `os._exit(92)` 中断后，目标已是完整校验文件，并暂时多一个指向同一 inode 的隐藏暂存硬链接（两者 `nlink=2`、`samefile` 为真、摘要一致）。重新打开工作区调用 `cleanup_staging()` 只删除该暂存链接，目标恢复 `nlink=1` 且内容/摘要不变；重复清理返回空列表，不再触碰目标。该边界不扩大清理范围，只按前缀处理当前工作区 `restore/` 下的暂存项。

**清理**：正常 `Workspace.cleanup()` 先清理暂存，再删除整个合成工作区，并在 `.runtime/` 为空时删除该目录。`cleanup_staging()` 只扫描当前工作区的 `backups/` 与 `restore/` 两项前缀（`.staging-backup-*`、`.staging-restore-*`），不扫描其他工作区，也不删除已发布目标、已有备份或 `.lock` 文件。若进程被强杀留下 `.runtime/ws-*`，其中只会有本工具生成的合成数据；确认没有演练进程运行后，可安全执行 `rm -rf spikes/data-integrity/.runtime`。演练代码不会把临时目录指向其他位置。

### 5. 并发锁与 SQLite 忙锁有界退出

- **工作区互斥**：`backup_database()`、`restore_backup()`、`Workspace.cleanup_staging()` 与 `Workspace.cleanup()` 在操作开始时对当前工作区根目录 `.lock` 执行 `fcntl.flock(fd, LOCK_EX | LOCK_NB)`。冲突不等待、不轮询，立即抛出 `WorkspaceBusyError`；锁文件为普通文件、拒绝符号链接/硬链接别名。
- **失败与异常退出**：锁覆盖“检查目标是否已存在 → 写入暂存 → 校验 → 原子发布”的全过程。持锁进程正常退出、抛出异常、被 `os._exit` 或强杀后，内核自动释放 `flock`，残留 `.lock` 文件不妨碍重试；但不会自动扫除其他工作区或未释放的锁。
- **同名校验**：胜者持锁期间另一方在锁处被拒绝；胜者完成并释放锁后，同名备份/同目标恢复在锁内重新校验现有目标并抛出 `SafetyError`，不会覆盖或替换。仅一个进程进入暂存和发布路径，竞争失败者不会创建、清理或改写任何暂存/已发布数据。
- **SQLite 忙锁**：只读连接默认 `timeout=0.25s`；在线备份使用 `pages=1`、`sleep=0.01s`，并在进度回调中检查 0.5s 截止时间。若 SQLite 持续返回 `SQLITE_BUSY`/`SQLITE_LOCKED`（例如另一连接持有 `BEGIN EXCLUSIVE`），达到截止时间即抛出 `SqliteBusyError`，清理本次暂存且不发布；不会进入无限重试或忙等循环。释放 SQLite 锁后同名重试成功。
- **有界收尾**：测试/演练子进程通过 stdin/stdout 管道和 `select` 做确定性闸门同步，子进程自身带 10s 闸门超时，父进程读取/等待带超时，异常路径 `terminate` 后超时升级 `kill` 并 `wait` 回收；不使用随机 `sleep` 碰运气，不留孤儿进程。

## 限制与非目标（首版）

- 仅支持本工具固定生成的合成 schema（`drill_meta`、`parents`、`children`）；不是通用数据库检查器，不提供外部数据库路径入口，也不做修复。
- 锁只在同一本地工作区内串行化变更操作，且为立即失败策略（没有排队/阻塞等待或超时等待队列）；不协调多个工作区，不提供备份保留/轮转/清理、增量备份、压缩、加密、远程复制或 UI。
- SQLite 忙锁超时是固定的本地有界常量（连接 0.25s、在线备份截止 0.5s、重试间隔 0.01s），不提供 CLI 调参；适用于本合成小库，不用于调整生产数据库锁参数。
- `SHA-256 + backup.json` 用于发现损坏和相对元数据的篡改，不是数字签名；能同时恶意重写数据库和元数据并重新计算摘要的攻击者不在首版防护范围。
- `PRAGMA integrity_check`/`foreign_key_check` 验证 SQLite 结构与已声明外键，不验证业务语义；本 spike 的合成数据摘要仅针对固定合成表。
- 依赖 POSIX 文件系统与本地 `flock` 语义（同目录 `os.link`、目录 `fsync`、`os.rename`、`fcntl.flock`）；未在 Windows、网络文件系统或分布式锁环境验证。
- 仅在本机当前登录会话的 SSD1 工作树上用 Python 标准库 SQLite 验证；未做长时间高并发压力、随机 SIGKILL 时序扫描、断电/内核崩溃恢复，未接入真实应用或日用数据。

## 验收标准

1. 执行 `python3 -B spikes/data-integrity/integrity_drill.py drill` 退出码 `0`，JSON 中 `status` 为 `ok` 且 11 个场景全部 `passed: true`。
2. 执行 `python3 -B spikes/data-integrity/integrity_drill.py test` 退出码 `0`，18 个测试全部通过（`python3.12` 与默认 `python3` 均以 `-B -W error` 重复验证）。
3. 正常库与 WAL 场景：`integrity_check` 为 `ok`、`foreign_key_check` 为空；WAL 已提交的 1001/1002 进入备份和恢复结果，未提交的 9999 不进入；恢复后可复核合成数据，源库与已有备份字节不变。
4. 损坏、截断、外键异常：`check_database()` 返回失败；`backup_database()` 拒绝且不发布备份或残留暂存项；源文件不被改动。
5. 备份校验：干净备份可重复通过；数据库字节篡改、元数据摘要/合成摘要篡改、附加 sidecar、截断/损坏备份均被拒绝，恢复随之失败且无误报。
6. 异常中断：注入异常与子进程硬杀均不发布不完整结果；源库和已有备份保持完好；清理暂存后可恢复、重试成功。
7. 隔离恢复：恢复到独立新文件并通过一致性与合成数据复核；拒绝原库、已有目标、路径别名、符号链接、硬链接、sidecar 残留、恢复目录外路径和符号链接父目录。
8. 并发与忙锁：两个独立进程竞争同名备份/同一恢复目标时仅一个成功，另一方明确失败且不覆盖；活跃暂存不被清理；SQLite 独占锁下备份在限定时间内失败、无忙等、无发布，释放后可重试成功。
9. 发布后中断：备份发布后中断并重新打开工作区仍可校验，清理不伤备份；恢复 `os.link` 后、删除暂存链接前中断会留下同 inode 硬链接对，清理仅移除暂存使目标 `nlink=1`，重复清理无害，内容/摘要/源/已有备份正确。
10. 运行结束后无 `.runtime/`、`__pycache__`、孤儿进程或生成物残留；`git status` 仅显示 `spikes/data-integrity/` 下修改。

## 已验证环境

- 系统：macOS，工作树位于 `/Volumes/SSD1/.codex/worktrees/dsh-d01/U-AETHERIA`（分支 `lgw/dsh-d01`，增量基线 `2d7534f`）
- Python `3.15.2` 与 `3.12.13`（标准库），均在 `-B -W error` 下验证；默认 Python 对应 SQLite `3.54.1`
- 测试方式：仅临时合成库，未接触任何日用/真实数据库
