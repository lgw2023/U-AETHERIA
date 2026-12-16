# tools-runtime 执行机制尖刺

独立、零外部依赖的 Python 标准库实现，全部文件位于 `spikes/tools-runtime/`。只负责执行机制：工具注册、权限声明、严格参数校验、同步/异步调用回执、超时/取消、幂等去重、插件生命周期、声明式 Manifest 受控加载、宿主可选的异步任务授权与资源治理，以及显式启用的本地 SQLite 持久占用与只读回执查询；另提供 T 系列实验性的进程内版本化 JSON 接口适配器与只读工具目录。不决定何时或是否使用工具，也不接入现有产品。默认 `ToolRuntime()` 仍是纯内存实现，不触碰磁盘。

## 运行与测试

在仓库根目录执行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/durable_example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/interface_example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/p0_example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/p1_example.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s spikes/tools-runtime/tests -v
```

- `example.py`：纯内存完整生命周期与调用示例。
- `durable_example.py`：在隔离临时目录中用 SQLite 展示同实例重试、重开后摘要查询/重试、权限拒绝、冲突，以及真实子进程发生合成计数后崩溃时保持 `unknown` 且不重复执行；退出时自动清理临时目录。
- `interface_example.py`：纯内存 JSON 接口演示，串起目录发现、调用、重复、查询、撤权、伪造授权拒绝与停用；不涉及磁盘、网络或真实副作用。
- `p0_example.py`：纯内存串联 Manifest 声明加载/拒绝/启动、异步提交/排队/队满/取消/查询/重复/撤权/关闭、插件停用与卸载；不涉及磁盘、网络或真实副作用。
- `p1_example.py`：纯内存串联可撤销/过期任务授权、同名不同授权隔离、自动终态正文回收、撤权后拒绝访问、容量上限拒绝与主动回收；不涉及磁盘、网络或真实副作用。
- 测试共 90 项：原有 67 项保持通过；新增 11 项任务授权（授权校验/隔离、撤销/到期、等待返回、排队容量释放、SQLite 认领期间拦截、阻塞取消回调占槽、错工具、回收后绑定、自动监控过期、跨管理器/直调缓存隔离）与 12 项资源治理（构造校验/计数、自动终态历史回收、等待者完整回执、主动回收与活动/清理/等待者保护、容量拒绝、SQLite 历史保留与 Unknown、失败/超时回收不重放、定长指纹与敏感参数/引用清理、所有者绑定运行时回收、关闭后管理器 GC、治理并发与统计收敛、真实并发直调等待者与延期自动压缩）。测试和示例只使用 `tempfile.TemporaryDirectory()`、合成计数与无害内存数据，不访问网络、私有数据或真实桌面。已在本机 Python 3.12 与 3.15 运行；其他版本/平台未验证。

## 文件

- `tools_runtime/schema.py`：`ParamSpec`、严格参数校验、规范化指纹与 JSON 结果快照。
- `tools_runtime/models.py`：请求、授权、取消令牌、插件/工具声明、回执与 `ReceiptQuery`。
- `tools_runtime/runtime.py`：注册、生命周期、调用、超时取消、幂等记录、持久调用与只读查询；内部提供执行前授权守卫与内存 `_requests` 结果正文压缩/计数。
- `tools_runtime/json_strict.py`：JSON 接口与 Manifest 共用的严格 UTF-8/JSON 解析上限（大小、深度、重复键、非有限数）。
- `tools_runtime/async_tasks.py`：宿主侧异步任务管理器（有界 FIFO、固定并发槽、状态/取消/关闭、不合作线程占槽、可撤销/过期任务授权、终态历史/正文回收与容量治理）。
- `tools_runtime/manifest.py`：版本化 Manifest 严格校验、宿主白名单绑定与受控注册。
- `tools_runtime/store.py`：显式 SQLite 存储后端、schema/行校验与错误分类。
- `tools_runtime/interface.py`：只读目录、严格 JSON 解析与版本化进程内接口适配器。
- `example.py` / `durable_example.py` / `interface_example.py` / `p0_example.py` / `p1_example.py`：内存示例 / 本地恢复示例 / JSON 接口示例 / Manifest+异步综合示例 / 任务授权与资源治理示例。
- `tests/test_tools_runtime.py`：原 25 项内存与并发回归。
- `tests/test_durable_*.py`、`tests/durable_child.py`、`tests/durable_test_support.py`：持久化、查询、故障、路径/编码回归与真实子进程测试。
- `tests/test_interface_*.py`：目录快照、权限/生命周期过滤、严格解析拒绝与适配器语义测试。
- `tests/test_async_tasks.py`：异步队列、并发、快照、权限、取消/超时/关闭、生命周期与持久化回归。
- `tests/test_async_grants.py`：任务授权校验与隔离、撤销/到期、等待/取消/重复拒绝、SQLite 认领阻断、阻塞回调、自动监控与错工具回归。
- `tests/test_async_resources.py`：自动/主动回收、活动/清理/等待者保护、容量拒绝、运行时缓存压缩、SQLite 历史与 Unknown 保留、失败/超时不重放回归。
- `tests/test_manifest.py`：Manifest 严格解析、绑定不匹配、注入拒绝、原子注册冲突与生命周期测试。

## 接入接口

默认纯内存：

```python
from tools_runtime import (
    Authorization, CancellationToken, ParamSpec, PluginSpec, ToolContext,
    ToolRequest, ToolRuntime, ToolSpec,
)

def handler(arguments, context: ToolContext):
    if context.cancellation.wait(0.1):  # True 表示已取消
        return None
    return {"echo": arguments["text"]}

runtime = ToolRuntime(cleanup_grace_s=0.5)
runtime.register_plugin(PluginSpec(
    plugin_id="demo",
    tools=(ToolSpec(
        tool_id="demo.echo",
        description="Echo text in memory.",
        parameters={"text": ParamSpec("string", min_length=1, max_length=40)},
        permissions=frozenset({"demo.write"}),
        handler=handler,
        default_timeout_s=1.0,
    ),),
    on_start=None, on_disable=None, on_uninstall=None,
))
runtime.start_plugin("demo")
receipt = runtime.invoke(
    ToolRequest("req-1", "demo.echo", {"text": "hello"}),
    Authorization.of("demo.write"),        # 必须显式传入授权
    timeout_s=0.5,                         # 可覆盖工具默认超时
    cancel_token=CancellationToken(),      # 上游可主动 cancel()
)
query = runtime.query_receipt("req-1", "demo.echo", Authorization.of("demo.write"))
runtime.disable_plugin("demo")
runtime.uninstall_plugin("demo")
```

显式启用本地 SQLite 持久化（只接受独立本地文件路径；构造时将相对路径绑定为确定的绝对路径，后续工作目录变化不影响读写；拒绝 `file:` URI、`:memory:`、NUL 及其他非字符串路径；带空格的正常文件名可正常使用）：

```python
from tools_runtime import SqliteStore, ToolRuntime

runtime = ToolRuntime(store=SqliteStore("/path/to/dedicated-tools.sqlite3"))
```

`PluginSpec` 的 `tools` 至少一个；`on_start`/`on_disable`/`on_uninstall` 为无参可调用对象或 `None`。处理函数签名为 `handler(arguments, context)`；`ToolContext` 提供 `tool_id`、`request_id` 和 `cancellation`。每个独立实例/进程仍需自行注册并启动相同声明后，才能调用或查询对应工具。

声明标识使用 `[A-Za-z][A-Za-z0-9_.:-]{0,127}`，请求标识使用 `[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}`，参数名使用 `[A-Za-z_][A-Za-z0-9_]{0,63}`。`ToolSpec.permissions` 只接受非映射的内置有限集合（`set`/`frozenset`/`list`/`tuple`），元素必须全部是合法权限标识，注册时快照；空集合合法，映射、生成器、字符串或混合非法元素整条声明返回 `INVALID_DECLARATION`。`Authorization` 同样只接受这些有限集合且要求全部元素合法；任何畸形结构都会使整份授权无效，不会部分放行。`ParamSpec` 支持 `string`/`integer`/`number`/`boolean`/`array`/`object`，约束包括 `required`、`choices`、`min_value`/`max_value`、`min_length`/`max_length`、`items`、`fields`。未知字段一律拒绝；布尔值不等同整数；数值必须有限；字符串必须是可 UTF-8 编码的合法 Unicode（含嵌套值中的孤立代理码位在创建占位/落库前返回 `INVALID_ARGUMENTS`）；数组必须是 Python `list`；不注入默认值。正常参数的规范化 JSON 与 SHA-256 指纹算法保持不变，合法非 ASCII 字符继续按 UTF-8 编码参与指纹。

### 生命周期

状态：`registered`、`starting`、`running`、`disabling`、`disabled`、`uninstalling`、`uninstalled`。工具仅在 `running` 时可调用或查询；过渡态的新调用返回 `TOOL_UNAVAILABLE`，并发生命周期操作返回 `PLUGIN_BUSY`。

- 注册：校验整个声明后原子注册；无效声明返回 `INVALID_DECLARATION` 且不留下部分状态；重复插件标识返回 `PLUGIN_ALREADY_REGISTERED`；工具标识冲突返回 `TOOL_ALREADY_REGISTERED`。
- 启动：`registered`/`disabled` 进入 `running`，调用一次 `on_start`；钩子异常回退到原状态并返回 `PLUGIN_START_FAILED`。已运行时重复启动返回 `ALREADY_RUNNING`，不重复调用钩子。
- 停用：`running` 先取消并等待在途调用收尾，再调用 `on_disable`，进入 `disabled`；钩子异常仍进入 `disabled`，返回 `PLUGIN_DISABLE_FAILED`。从 `registered` 停用不调用 `on_disable`；已停用重复停用返回 `ALREADY_DISABLED`。
- 卸载：`running` 时按顺序调用 `on_disable`、`on_uninstall`，否则只调用 `on_uninstall`；取消并等待在途调用后移除工具，进入 `uninstalled`。钩子异常仍完成卸载并返回 `PLUGIN_UNINSTALL_FAILED`；重复卸载返回 `ALREADY_UNINSTALLED` 且不再调用钩子。
- 插件标识和工具标识在单个运行时实例内永久保留，卸载后不可复用。卸载后调用返回 `TOOL_NOT_FOUND`，对已卸载插件启动/停用返回 `PLUGIN_UNINSTALLED`。

### 回执

`ToolReceipt` 固定字段：`request_id`、`tool_id`、`status`、`code`、`message`、`result`。失败/未知/摘要回执的 `result` 为 `None`。错误 `message` 为固定通用文案，不包含原始异常文本、参数值或取消原因。

成功 `result` 限定为 JSON 数据：`None`、`bool`、`int`、有限 `float`、`str`、`list`，以及键全为字符串的 `dict`。处理函数返回时立即校验并生成独立快照；每次回执（包括首次调用、并发重复和缓存重放）都重新深拷贝该快照，处理函数继续持有原对象或任一调用方修改自己的 `result` 都不会影响缓存与其他回执。不支持的结果（元组、集合、非字符串键、NaN/Infinity、自定义对象、循环引用等）按 `TOOL_FAILED` 稳定失败并缓存，重试同一 `request_id` 不会再次执行处理函数。

`status/code`（内存及持久执行）：`ok/OK`、`denied/PERMISSION_DENIED`、`invalid/INVALID_REQUEST` 或 `INVALID_ARGUMENTS`、`not_found/TOOL_NOT_FOUND`、`unavailable/TOOL_UNAVAILABLE`、`conflict/REQUEST_CONFLICT`、`failed/TOOL_FAILED`、`timeout/TIMEOUT`、`cancelled/CANCELLED` 或 `PLUGIN_STOPPED`。结果正文被回收后的内存记录重复命中返回 `terminal_summary/<原终态码>`（`result=None`、固定回收摘要文案，保留原终态 `code`，不伪装成普通 `ok/null`、绝不重放）；持久模式另有：`terminal_summary/<已存终态码>`、`unknown/OUTCOME_UNKNOWN`（已有持久占用但无可信终态）、`unknown/TERMINAL_WRITE_FAILED`（本实例已执行但终态写入失败）、`storage_error/STORAGE_UNAVAILABLE` 或 `STORE_UNTRUSTED`（认领/读取失败，未执行）。

`LifecycleReceipt` 固定字段：`plugin_id`、`status`、`code`、`message`、`state`、`tools`；`status` 为 `ok` 或 `error`，`to_dict()` 将 `tools` 转为列表。

只读查询返回 `ReceiptQuery`，固定字段：`request_id`、`tool_id`、`state`、`status`、`code`、`message`、`result_available`（始终为 `False`，不携带结果正文）。`state` 可为：`terminal`（`status/code` 为原终态摘要）、`unknown`（无可信终态）、`not_found`（该工具下无记录，含同 ID 属于其他工具的情况）、`denied`、`tool_not_found`、`tool_unavailable`、`invalid_request`、`storage_error`（`code` 为 `STORAGE_UNAVAILABLE` 或 `STORE_UNTRUSTED`）。跨实例重试终态请求返回 `status="terminal_summary"` 与已存终态 `code`，`result=None`，明确区别于原实例首次返回的成功结果。

## 权限、校验与内存幂等

调用顺序固定为：请求信封与超时校验 → 工具存在且插件 `running` → 授权检查 → 参数严格校验 → 本地幂等查表 →（显式持久化时）持久占用。授权必须为合法结构的 `Authorization`；缺失、非该类型、结构畸形或无所需权限一律 `PERMISSION_DENIED`，默认拒绝，畸形授权即使面对零权限工具也拒绝。权限、参数、工具可用性失败不会创建幂等记录、不会持久占用，也不会执行处理函数。

默认内存模式的幂等范围仅限当前 `ToolRuntime` 实例的内存生命周期。键为全局 `request_id`；请求指纹为 `(tool_id, 规范化参数 JSON)`，授权、超时和取消令牌不参与指纹，但每次调用仍先做当前权限与可用性检查：

- 相同键、相同指纹且已完成（含失败、超时、取消）：返回等价的终态回执（成功结果使用新的隔离副本），不再次执行。
- 相同键、相同指纹且仍在途：同实例并发调用等待首个执行结束并复用其回执，不再次执行；并发重复调用自身的 `timeout_s`/`cancel_token` 不改变首个执行的控制。
- 相同键、不同工具或不同参数：立即返回 `REQUEST_CONFLICT`，不执行，也不会干扰在途的首个调用。
- 无权限、工具未运行或已卸载时不返回缓存结果，分别得到权限/可用性/未找到回执；缓存不能绕过权限或生命周期检查。

内存幂等记录不长期保存 `canonical_arguments` 明文 JSON：`_RequestRecord.fingerprint` 与异步管理器任务记录只保存规范化参数的 SHA-256 定长十六进制摘要，与 SQLite `tool_requests.fingerprint` 使用同一算法且不二次散列（既有 SQLite 数据库无需迁移）；参数比较、跨管理器/直调冲突判定均基于该摘要。结果正文被管理器主动回收后，同实例内存重复命中返回上述 `terminal_summary/<原终态码>` 摘要（`result=None`），`query_receipt` 仍返回 `terminal` 且 `result_available=False`、保留原终态状态与 `code`；绝不重放处理函数。默认未回收时旧内存/同步/JSON 行为保持不变。

## 显式 SQLite 持久化与恢复

启用方式仅为构造 `ToolRuntime(store=SqliteStore(path))`。`SqliteStore` 使用 Python 标准库 SQLite，默认 `busy_timeout_s=5.0`，只接受本地文件路径。数据库必须是本运行时专用文件；默认不创建任何数据库，不静默退回内存。

### 占用与终态写入

1. 通过前述权限、参数、工具可用性校验后，实例先在本地登记占位记录；随后在短 `BEGIN IMMEDIATE` 事务中检查并插入 `phase='claimed'` 行（或读取已有行），提交后**才**启动处理函数。处理函数运行期间不持有数据库连接或锁。
2. 同一 `request_id` 在共享同一数据库的多个实例/进程间原子竞争：仅认领成功者执行；已有 `claimed` 行返回 `unknown/OUTCOME_UNKNOWN`，不等待、不接管、不执行。已有 `terminal` 行返回终态摘要，不执行。相同 `request_id` 不同工具或不同参数返回 `REQUEST_CONFLICT`。
3. 处理函数结束（成功、失败、超时、取消、插件停止）后，先在短事务中写入 `phase='terminal'` 与稳定终态码（`OK`、`TOOL_FAILED`、`TIMEOUT`、`CANCELLED`、`PLUGIN_STOPPED`），再完成本实例回执与等待者唤醒。写入失败不能返回成功/失败终态：本实例返回并缓存 `unknown/TERMINAL_WRITE_FAILED`，持久行仍为 `claimed`。
4. 不设租约、过期或自动接管：实例崩溃、重启、超时或终态写入失败导致缺少可信终态时，该行保持 `claimed`；查询返回 `state="unknown"`，重试返回 `unknown/OUTCOME_UNKNOWN`，绝不会自动再次运行处理函数。需要再次尝试副作用时必须由上游明确决定并使用新 `request_id`；本机制不能解决那个新请求可能带来的重复副作用。
5. 同实例的既有行为尽量保留：同实例在途重复调用仍等待并拿到本实例完整结果（含 `result`）；同实例已完成重试仍返回本地完整成功回执。跨实例/重启后只返回状态摘要，原结果正文从不落库。持久模式同实例已持久化的本地终态缓存仍保持该语义；新请求、新实例调用及只读查询均以存储为准，存储故障不会启动处理函数或退回内存执行。

不宣称跨进程或跨系统 exactly-once：同一数据库内的占用机制用于避免同一 `request_id` 被自动重复执行，但数据库被删除/替换/回滚到旧备份、调用方换新 ID 重试、插件自身重试副作用或不可信存储篡改都不在保证范围内。

### 超时与取消的副作用含义

持久模式仍保留 `TIMEOUT`、`CANCELLED`、`PLUGIN_STOPPED` 作为可信终态码（前提是终态写入成功）。这些码只表示运行时的等待/调度状态：请求在截止或取消时被停止等待并持久化为该终态，**不表示处理函数没有产生副作用**；处理函数可能已提交部分效果，或在忽略取消时继续产生迟到副作用。重试同一 `request_id` 只会得到该持久终态摘要，不会再次执行；需要确认实际副作用时必须由上游对账。

### 只读查询与权限隔离

`query_receipt(request_id, tool_id, authorization)` 只读、不占用、不执行：

- 先校验标识 → 当前实例中工具已注册且插件 `running` → 显式 `Authorization` 通过工具所需权限；失败时返回对应拒绝/不可用状态，且在权限拒绝、工具缺失/不可用、无效请求时不会访问存储。
- 持久模式查询以只读 SQLite 连接（`mode=ro` 与 `query_only`）读取，只按 `request_id + tool_id` 过滤；对无权限工具、未注册/停用工具或同 ID 属于其他工具的情况不返回任何终态信息（同工具查询其他工具占用过的 ID 得到 `not_found`）。不读取本实例缓存作为存储故障的降级。
- 查询不创建数据库、不初始化 schema、不写入行；数据库文件不存在且父目录存在时返回 `not_found`，父目录缺失返回 `storage_error`，已有文件无法读取/损坏/不匹配时返回 `storage_error`。删除数据库文件等价于清空该存储的全部回执记录。
- 查询结果始终 `result_available=False`；`terminal` 只含原 `status` 与稳定 `code`，不含参数或结果正文。

### 存储数据、隐私与删除边界

`tool_requests` 表仅存五列：`request_id`、`tool_id`、`fingerprint`（校验后规范化参数的 SHA-256 十六进制摘要）、`phase`（`claimed`/`terminal`）、`outcome_code`（终态码）。**不落库**原始参数、结果正文、授权/权限列表、异常文本、密钥或处理函数对象；`PRAGMA user_version=1` 标记版本，且要求库中仅存在这一张预期 DDL 的表及该表由 SQLite 自动生成的主键索引（精确对象名匹配，不再使用 SQL `LIKE` 通配符；任何额外表/索引/视图/触发器，包括 `sqliteX...` 这类名称，都会拒绝）。损坏文件、非 SQLite 文件、schema 不匹配、额外对象或所访问行字段非法均返回 `STORE_UNTRUSTED`，拒绝执行/查询；无法打开、只读、锁超时或磁盘写入错误返回 `STORAGE_UNAVAILABLE`。这些校验只覆盖已检查的 schema 对象/DDL 与被访问行的字段约束，无法发现保持合法外观的数据替换、整库替换或使用另一个合法 schema 数据库冒充，需要依赖本地文件权限与可信存储边界。

可信范围是能调用本运行时并使用同一数据库文件的本地上层调用方；权限判断仍由调用方显式传入的 `Authorization` 表达，数据库本身不是多租户或加密存储。`request_id` 与 `tool_id` 明文存储，摘要不可逆但可能被枚举比对，请把数据库放在合适的本地私有目录并控制文件权限。备份、复制或恢复旧数据库可能回滚回执状态并允许同一 ID 再次执行；删除数据库会丢失全部占用与终态记录。本实现不提供自动保留期、清理、压缩、加密或跨数据库对账；备份/删除应在运行时停止后一致执行，不将旧备份恢复到已删除/已撤权的范围。

## 进程内 JSON 接口适配器（T 实验接口）

本节接口属于 T 系列实验接口，**不声称是正式 Core/DSH 协议**：只在当前 Python 进程内调用，不开端口或服务，不做自动决策、调度策略、任务分发或动态装载，也不接入现有产品。调用身份与权限由上游负责；宿主必须在消息外显式传入当前 `Authorization`、可选 `CancellationToken` 与 `timeout_s`。执行/查询沿用运行时 `request_id` 和原有幂等、Unknown、SQLite 持久化逻辑，不建立第二套执行器或幂等表。

### 公共只读工具目录

`ToolRuntime.list_tools(authorization) -> list[dict]` 与 JSON 操作 `list_tools` 使用同一实现：每次调用按当前插件 `running` 状态与显式授权过滤，按 `tool_id` 稳定升序返回，不返回未启动、停用、卸载或无权工具；撤权、停用、卸载立即影响后续目录、调用与查询。非 `Authorization` 对象返回空目录；`Authorization` 结构畸形时按既有规则整份拒绝（目录为空）。目录条目字段：

- `tool_id`、`description`、`plugin_id`。
- `permissions`：已声明权限 ID 的有序列表（不是宿主授权，也不回显宿主 grants）。
- `default_timeout_s`：工具声明的默认超时。
- `parameters`：顶层 `{type: "object", unknown_fields: "reject", fields: {...}}`；每个字段描述符固定包含 `type`、`required`、`choices`（列表或 `null`）、`min_value`、`max_value`、`min_length`、`max_length`、`items`（数组元素递归描述符或 `null`）、`fields`（对象字段递归映射或 `null`）、`unknown_fields`（对象为 `"reject"`，其他类型为 `null`）。字段映射按名称排序，未知字段规则在顶层及每个嵌套对象显式声明。

目录完全由注册时校验并保存的 `_Tool`/`ParamSpec` 快照重新构造纯 JSON 值；不包含 handler、内部引用、宿主授权或上下文。修改注册时传入的原参数/嵌套字段/权限列表，或修改返回的目录对象，都不会改变运行时快照、后续目录或实际参数校验；每次返回都是新的独立副本。注册时会直接用实际将公开的目录描述符做严格 JSON/UTF-8 编码检查：描述含孤立代理码位、嵌套字符串 `choices` 不可 UTF-8 编码、整数约束/枚举超出 Python JSON 整数编码上限等情况会使整条插件声明原子返回 `INVALID_DECLARATION`，不注册、不占用插件/工具 ID，也不会影响其他正常工具继续出现在目录中；合法 Unicode 描述与选项正常接受。该注册校验不改变处理函数执行后结果无法编码时专用的 `RESPONSE_SERIALIZATION_FAILED` 语义。

### 适配器与消息字段

```python
import json
from tools_runtime import Authorization, CancellationToken, ToolInterfaceAdapter

adapter = ToolInterfaceAdapter(runtime, max_message_bytes=65536, max_depth=32)
response_text = adapter.handle(
    json_message,                              # str 或严格 UTF-8 bytes
    Authorization.of("demo.run"),              # 仅宿主在消息外提供
    cancel_token=CancellationToken(),          # 可选；仅 invoke 使用
    timeout_s=0.5,                             # 可选；仅 invoke 使用
)
response = json.loads(response_text)
```

`handle` 始终返回可 UTF-8 编码的 JSON 字符串；输入上限默认 65,536 UTF-8 字节、嵌套深度 32，均可在构造时以正整数调整。请求必须是单层 JSON object，协议版本固定为 `version: 1`，公共字段：

- `version`：整数 `1`；缺失/错误类型返回 `INVALID_MESSAGE`，其他整数返回 `UNSUPPORTED_VERSION`。
- `operation`：`"list_tools"`、`"invoke"` 或 `"query_receipt"`；未知字符串返回 `UNSUPPORTED_OPERATION`，不开放管理操作。
- `message_id`：与响应关联的标识，格式同运行时请求 ID（`[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}`）。

操作字段严格限定（多余字段包括请求内伪造的 `authorization` 一律 `UNKNOWN_FIELD`，零调用）：

- `list_tools`：仅公共字段。
- `invoke`：公共字段 + `request_id`（字符串）、`tool_id`（字符串）、`arguments`（JSON object）。运行时仍按既有规则校验标识与参数并写入原有幂等记录。
- `query_receipt`：公共字段 + `request_id`、`tool_id`（字符串）；不接受 `arguments`。

请求字段 JSON 类型错误返回 `INVALID_MESSAGE`；字符串标识的格式/内容校验继续由运行时执行并保留其原有 `invalid_request` 回执/查询语义。`authorization`、`cancel_token`、`timeout_s` 只接受宿主参数：缺失或非 `Authorization` 返回 `INVALID_HOST_AUTHORIZATION`；非法取消令牌或非法超时（非正、非有限、超过 `threading.TIMEOUT_MAX`）返回 `INVALID_HOST_CONTROL`；这些拒绝均发生在运行时调用前。`timeout_s` 仅对 `invoke` 生效，其他操作忽略但同样校验合法性。

响应 envelope 固定包含 7 个字段：

```json
{
  "version": 1,
  "operation": "invoke",
  "message_id": "m-1",
  "ok": true,
  "request_id": "req-1",
  "result": {},
  "error": null
}
```

- `ok=true` 表示适配层成功处理了消息；`result` 为目录列表、`ToolReceipt.to_dict()` 或 `ReceiptQuery.to_dict()`，保留运行时的终态摘要、`unknown`、冲突、拒绝、失败、超时/取消等全部语义（语义失败仍是 `ok=true` 的运行时回执，不是协议错误）。
- `ok=false` 表示协议/宿主上下文/响应序列化失败；`result` 为 `null`，`error` 固定为 `{code, message}`。`operation` 仅在参数为已知操作时回显，`message_id`/`request_id` 仅在格式有效时回显；其余为 `null`，不回显未知操作、无效标识、字段值、参数、异常或堆栈。
- 稳定错误码：`INVALID_MESSAGE_TYPE`、`INVALID_ENCODING`、`MESSAGE_TOO_LARGE`、`MESSAGE_TOO_DEEP`、`MALFORMED_JSON`、`DUPLICATE_KEY`、`NON_FINITE_NUMBER`、`INVALID_MESSAGE`、`UNSUPPORTED_VERSION`、`UNSUPPORTED_OPERATION`、`UNKNOWN_FIELD`、`INVALID_HOST_AUTHORIZATION`、`INVALID_HOST_CONTROL`、`RESPONSE_SERIALIZATION_FAILED`、`INTERNAL_ERROR`。所有错误消息为固定通用文案。

严格解析在调用运行时前完成：拒绝非 str/bytes 输入、非法 UTF-8 或含孤立代理码位的 Python 字符串、超字节/超嵌套上限、语法错误或顶层非 object、任意层级重复键、`NaN`/`Infinity`/溢出浮点、未知字段/操作/版本与错误类型；拒绝路径均不创建占位、不落库、不调用处理函数，同 ID 后续合法请求不受影响。对 `str` 输入先用字符数作廉价上限判断（UTF-8 每字符至少占 1 字节，明显超限时不先做全量编码分配），通过后再严格编码并精确按 UTF-8 字节数限制；`bytes` 直接按字节数限制。

若处理函数已执行而运行时回执中的成功结果无法序列化为合法 UTF-8 JSON（例如超大整数或孤立代理码位结果），适配器返回 `ok=false`、`error.code="RESPONSE_SERIALIZATION_FAILED"`，与 `ok=true` 的 `failed/TOOL_FAILED` 工具执行失败明确区分；适配器不会重放处理函数。相同 `request_id` 重试仍受运行时幂等记录约束（通常再次得到该响应序列化错误，处理函数调用次数不增加）；可另用 `query_receipt` 查看运行时终态摘要。

### 信任边界与接口限制

上游是受信的同进程调用方：它负责认证调用身份、选择当前授权并实施本地访问控制。适配器不提供传输层认证、签名、加密、多租户隔离、服务端口、跨进程/跨主机传输或正式 JSON-RPC 规范；消息正文按不可信输入严格解析。适配器不改变运行时边界：取消为协作式，超时/取消不能证明无副作用，持久化 `unknown` 不自动重放，SQLite 查询/调用语义与前述章节一致。

## 异步任务执行管理（宿主 API）

`AsyncTaskManager` 是宿主进程内公共 API；JSON v1 适配器不暴露异步管理或 Manifest 管理操作。管理器复用 `ToolRuntime` 的参数/权限校验、执行、幂等、SQLite 与生命周期逻辑，不建立第二套幂等或持久化存储。

```python
from tools_runtime import AsyncTaskManager, Authorization, ToolRequest

auth = Authorization.of("demo.write")
manager = AsyncTaskManager(
    runtime,
    max_concurrency=2,       # 1..256，固定工作线程数
    max_queue_size=16,       # 正整数，等待队列上限
    shutdown_timeout_s=1.0,  # 关闭等待上限
    max_terminal_history=None,  # 可选：保留完整数据的最近终态任务数，None 保持旧行为
    max_tracked_tasks=None,     # 可选：任务记录总容量，None 不限制
    clock=None,                 # 可选：授权到期时钟，默认 time.monotonic
)
submitted = manager.submit_task(
    ToolRequest("req-1", "demo.echo", {"text": "hi"}),
    auth,                             # 仅宿主显式传入；旧 Authorization 调用保持兼容
    timeout_s=None,                   # 可选执行超时覆盖
)
status = manager.query_task("req-1", "demo.echo", auth)
status = manager.wait_task("req-1", "demo.echo", auth, timeout_s=2.0)
cancelled = manager.cancel_task("req-1", "demo.echo", auth)
shutdown = manager.shutdown(timeout_s=1.0)

# 可选任务授权：仅宿主可颁发/撤销；名称只是标签，不构成身份
grant = manager.issue_task_authorization(
    auth, name="ops", expires_in_s=30.0
)
granted = manager.submit_task(
    ToolRequest("req-grant", "demo.echo", {"text": "hi"}), grant
)
revocation = manager.revoke_task_authorization(grant)
stats = manager.stats()
reclaimed = manager.reclaim(keep_terminal=0)
```

- **提交与快照**：`submit_task` 非阻塞。`authorization` 可为旧的 `Authorization`（保持原有权限快照语义）或宿主签发的 `TaskAuthorization`；校验请求标识、授权、超时、工具/插件当前 `running`、权限与参数；提交时复制规范化参数、选定超时、授权/所需权限快照及插件代际（generation）。参数比较指纹只保留规范化参数的定长 SHA-256 摘要，不永久保留 canonical 明文 JSON。执行时由运行时重新校验工具可用性、权限、参数与插件代际。拒绝不占用 `request_id`/队列/线程：`TaskStatus.state="rejected"`，`accepted=False`，保留稳定 `code`（`INVALID_REQUEST`、`INVALID_ARGUMENTS`、`PERMISSION_DENIED`、`TOOL_NOT_FOUND`、`TOOL_UNAVAILABLE`、`REQUEST_CONFLICT`、`QUEUE_FULL`、`CAPACITY_EXCEEDED`、`SHUTTING_DOWN`）。
- **FIFO、队列与并发**：固定 `max_concurrency` 个守护工作线程从有界 FIFO 队列取任务，不为每次提交新建管理线程；未完成任务总数上限为 `max_concurrency + max_queue_size`，并发槽全忙时等待队列最多 `max_queue_size`。队满明确返回 `QUEUE_FULL`，不调用处理函数。管理锁只在入队、状态转换和队列操作时短持，绝不在处理函数运行期间持有。
- **重复与冲突**：管理器已知的相同 `request_id`、相同工具、相同规范化参数指纹且**授权匹配**时返回当前状态且 `accepted=True, duplicate=True`，不新增队列项、不重复执行；相同 `request_id` 不同工具/参数立即拒绝为 `REQUEST_CONFLICT`。若旧记录属于 `TaskAuthorization` 任务而调用方使用原始 `Authorization`、其他授权或已撤销/过期授权，则在读取旧详情前统一拒绝为 `PERMISSION_DENIED`（不泄露冲突/摘要/回执），同名新授权不能恢复旧任务；旧 `Authorization` 任务的重复/冲突仍按旧行为。与同步调用或 SQLite 已有占用的同键语义继续由运行时幂等/冲突/摘要机制决定。处理函数异常返回脱敏的 `failed/TOOL_FAILED` 终态回执，不重复执行。
- **状态与权限**：`TaskStatus` 含 `request_id`、`tool_id`、`state`（`queued`/`running`/`terminal`/`rejected`/`denied`/`not_found`/`tool_not_found`/`tool_unavailable` 或运行时查询状态）、`status`、`code`、`message`、`accepted`、`duplicate`、`cancel_requested`、`result_available`、`receipt`（终态回执副本或 `null`）、`reclaimed`（终态重数据是否已回收，默认 `False`）。回收后的终态任务记录返回 `state="terminal"`、`status="terminal_summary"`、保留原终态 `code`、`result_available=False`、`reclaimed=True`、`receipt.result=None`；未回收记录保持原 `status/code/message` 与完整结果。对旧的 `Authorization` 任务，`query_task`/`wait_task`/`cancel_task` 继续按显式 `Authorization` 是否覆盖任务权限快照鉴权；无权返回 `denied/PERMISSION_DENIED` 且不带任务详情或回执，`tool_id` 不匹配或本管理器没有该 `request_id` 记录时安全回退只读 `runtime.query_receipt`（按请求工具当前可用性/权限得到摘要，不带正文、不等待、不修改或取消任何任务）。对由 `TaskAuthorization` 提交的任务，见下节隔离规则：不接受原始 `Authorization`、其他授权、已撤销或过期授权读取/操作。`wait_task` 等待到终态或 `timeout_s` 到期，到期返回当前非终态快照且不取消任务；等待期间若授权失效，会在唤醒后重新校验并返回 `denied/PERMISSION_DENIED`，不返回结果。默认配置（`max_terminal_history=None`）下管理器保留终态任务记录与完整回执副本（`ok` 全量回执 `result_available=True`，返回时深拷贝）直到管理器对象销毁；可选资源治理会保留最小指纹/终态摘要并回收重数据，见后文。
- **取消与生命周期**：排队任务取消立即移出队列并进入 `terminal/cancelled/CANCELLED`，释放队列容量；运行中取消设置 `cancel_requested=True`，`cancel_task` 非阻塞返回当前状态，并把取消回调派发到管理器启动时固定的取消工作线程（最多 `max_concurrency` 个，随管理器关闭回收，不按调用/关闭次数无限建线程）。停用或卸载插件时，管理器立即将对应排队任务原子取消为 `terminal/cancelled/PLUGIN_STOPPED`，运行中任务由运行时 `_stop_in_flight` 取消；插件代际守卫保证已取出但尚未进入运行时的旧任务在停用/重启后返回 `PLUGIN_STOPPED` 而绝不执行，卸载后工具不存在也不会执行旧任务。任务记录在插件停用/卸载后仍可按权限快照查询既有终态。
- **不合作/阻塞回调与并发上限**：运行时的超时/取消回执可能先于不合作处理线程退出返回；插件的 `context.cancellation.add_callback(...)` 也可能阻塞同步取消回调链。管理器的并发槽会一直占用到真实运行时处理线程退出（`worker_exited`）且已排队的取消回调派发返回（`cancel_done`），因此阻塞回调或未退出线程都不会让槽位提前释放、实际执行线程数突破 `max_concurrency`。此时任务可先显示 `TIMEOUT`/`CANCELLED` 终态，但对应槽位被隔离，后续任务保持在队列中；处理线程退出且回调放行后槽位自动恢复。不会强制杀死 Python 线程。
- **有界关闭**：`shutdown(timeout_s=None)` 幂等；先建立 deadline，再关闭提交、取消全部排队任务，并在管理锁内为运行中任务设置 `cancel_requested=True`、排入固定取消工作线程异步执行取消回调，绝不在关闭调用线程同步执行可能阻塞的插件回调。`ShutdownReceipt` 字段：`status`（`ok`/`timeout`）、`code`（`SHUTDOWN_COMPLETE`/`SHUTDOWN_TIMEOUT`）、`message`、`canceled_queued`、`canceled_running`、`unfinished_tasks`、`lingering_workers`。`unfinished_tasks` 是尚未收尾的活动执行槽；`lingering_workers` 统计处理线程未退出、取消回调派发未返回或任务仍 `running` 的滞留项。取消回调阻塞时在期限内返回 `SHUTDOWN_TIMEOUT`（`cancel_requested` 仍准确为真）；回调放行后可再次调用 `shutdown` 有界等待任务/线程收尾并返回 `SHUTDOWN_COMPLETE`。关闭移除生命周期监听、通知到期监控线程退出，并在剩余期限内 join 固定执行/取消线程与监控线程；重复调用不再派生线程。关闭不会解除未退出线程/阻塞回调对并发槽的占用。
- **SQLite 重启与 Unknown**：异步任务复用运行时持久占用/终态写入；新运行时/管理器原始 `Authorization` 提交相同 `request_id` 时由 SQLite 返回 `terminal_summary` 不重放，不同参数返回 `REQUEST_CONFLICT`，已有 `claimed` 占用返回 `OUTCOME_UNKNOWN`；`query_task` 对旧 `Authorization` 调用在无内存记录时回退只读查询得到摘要/Unknown。SQLite 指纹算法保持既有规范化参数 SHA-256 十六进制摘要，不因内存层改用定长摘要而二次散列或破坏已有库。排队任务、任务记录与 `TaskAuthorization` 不落库，重启后不会恢复或执行旧队列，也不会恢复旧授权。`TaskAuthorization` 任务在 SQLite 认领事务阻塞期间被撤销/到期时，守卫阻止 handler 启动，并把已认领行完成写为终态 `CANCELLED`（若终态写入失败仍按 Unknown/TERMINAL_WRITE_FAILED 处理）；`TaskAuthorization` 调用绝不回退读取 SQLite 摘要。

### 宿主可选任务授权（P1）

`TaskAuthorization` 是宿主通过管理器创建的可撤销、可限定有效期的任务授权能力；默认仍是普通 `Authorization` 调用，不启用也不影响原有 67 项行为。管理权只在宿主：`issue_task_authorization(authorization, *, name=None, expires_in_s=None)` 仅接受合法的 `Authorization`（沿用其最小权限，空权限合法但仍受工具所需权限检查），`name` 只是非空标签，不参与身份判断，`expires_in_s` 必须是合法正有限超时（不超过 `threading.TIMEOUT_MAX`）；管理器关闭后拒绝颁发。`TaskAuthorization` 公开字段为 `grant_id`（含随机命名空间的唯一不透明标识，避免跨管理器裸字符串碰撞）、`name`、`authorization`、`expires_at`（管理器时钟上的绝对到期点或 `None`）与只读 `permissions`；内部携带不可由消息/清单伪造的宿主令牌。JSON v1 消息、Manifest 和 `ToolRequest` 参数都不能颁发、撤销或扩展授权；伪造/其他管理器签发/已撤销/已过期/名称相同的新授权对象均不能访问旧任务。

- **绑定、隔离与可见性**：用 `TaskAuthorization` 提交的任务绑定到该授权的唯一 `grant_id` 与权限快照。查询、等待、取消与重复提交必须同时满足：调用方传入同一管理器签发的同一个有效 `TaskAuthorization`（身份为对象/令牌及 `grant_id`，不是 `name`）、该授权未撤销且未过期、其内含 `Authorization` 覆盖任务所需权限。原始 `Authorization`、其他授权、已撤销/过期授权、伪造/外部授权、错工具请求都不会读取任务详情/回执或取消任务：授权不匹配统一返回 `denied/PERMISSION_DENIED`；有效授权但本管理器无对应任务（或请求 `tool_id` 不匹配）返回 `not_found/REQUEST_NOT_FOUND`，不借助其他工具权限或运行时/SQLite 回退探测存在性；`TaskAuthorization` 查询/等待/取消从不回退到 `runtime.query_receipt` 读取旧持久摘要。旧 `Authorization` 任务与旧调用保持原权限快照/只读回退语义，但 `TaskAuthorization` 不能读写旧的 `Authorization` 任务，原始 `Authorization` 也不能读写 `TaskAuthorization` 任务。重名新授权因获得新 `grant_id` 永远不能恢复旧任务；回收后的最小墓碑仍保留原 `grant_id` 绑定。受管任务在运行时带有独立不透明所有权 token 与受保护标志：它不接管任何已存在的内存 `_requests` 或 SQLite 记录（无论来自旧授权、其他管理器还是重启前），碰撞时在运行时阶段返回 `conflict/REQUEST_CONFLICT`（不带旧摘要、旧结果或旧 Unknown，也不调用 handler；本管理器内旧请求 ID 的重复/冲突仍先由管理器墓碑按上述授权规则拒绝）。同一运行时上的原始 `Authorization` 直接 `query_receipt`/`invoke` 也不能通过内存缓存读取受管任务的结果正文（查询返回 `not_found`、调用返回 `REQUEST_CONFLICT`），旧 `Authorization` 任务自身缓存行为不变。
- **撤销与到期生效范围**：`revoke_task_authorization(grant_or_id) -> GrantRevocationReceipt`（字段 `grant_id`、`status`、`code`、`message`、`revoked`、`canceled_queued`、`canceled_running`；新撤销 `REVOKED`，重复撤销 `ALREADY_REVOKED` 且幂等，未知/外部引用 `GRANT_NOT_FOUND`）。撤销/到期为单向不可恢复；在同一管理锁内标记授权失效并：拒绝新提交；将排队任务立即移出 FIFO 队列、置为 `terminal/cancelled/CANCELLED`（`cleaned=True`）释放队列容量且绝不执行；对运行中/已取出任务设置 `cancel_requested=True` 并把取消回调派发到固定取消工作线程（不在撤销/关闭调用线程同步执行插件回调），运行中任务协作取消并写为 `CANCELLED`/`CANCELLED`（或已有终态）；已唤醒/等待中的 `wait_task` 会重新校验授权并返回拒绝，不返回结果。撤销/到期调用本身不等待回调或处理线程，阻塞回调或不合作处理线程不会拖住撤权/关闭；未退出的处理线程与未返回的取消回调仍占住真实并发槽，直到退出后槽位才恢复。`maintain()` 与默认时钟的单一固定监控线程会自动处理到期；使用自定义可控 `clock` 测试时，推进时钟后调用 `maintain()` 或任一管理器 API（如查询/提交/统计/回收）即可在同一锁内处理到期并唤醒等待者。
- **时间源与线性化边界**：授权到期只使用管理器 `clock`（默认 `time.monotonic`；`expires_at = clock() + expires_in_s`），不使用墙钟；`wait_task` 的等待超时仍使用真实 `time.monotonic`，运行时报文的处理超时使用运行时自己的单调时钟。撤销、到期、提交、查询、等待校验/返回、取消、重复判定和终态转换都以管理器 `_cond` 锁内的状态为线性化点；授权一旦观测为到期/撤销即永久失效。已取出但尚未启动的任务（包括 SQLite 认领事务阻塞期间）在执行路径上带有授权守卫：守卫是独立的不透明弱引用 token（只保存管理器弱引用、`grant_id` 与所需权限，不是闭包，不持有管理器/任务记录强引用；运行时完成后清空 `execution_guard` 引用）。运行时在进入处理函数前（SQLite 认领完成后、启动 worker 前及 worker 真正调用 handler 前）在管理器锁外调用该 token，token 在管理器锁内检查授权；若撤销/到期先于守卫的“有效”观测线性化，处理函数绝不会被调用（SQLite 已认领行会被写为终态 `CANCELLED`，而不是遗留未决或自动重放；若终态写入失败仍按既有 `TERMINAL_WRITE_FAILED`/Unknown 语义处理）。若守卫先观测到有效，则该任务已在撤销前线性化为“已授权启动”，随后到达的撤销/到期只触发协作取消，handler 可能已经进入并产生部分或全部副作用。
- **可见性与副作用限制**：授权失效后，该授权及任何其他授权/原始 `Authorization` 都不能再通过 `query_task`/`wait_task`/`cancel_task`/重复提交读取其终态回执或结果；宿主只能通过管理 API 的计数/统计、撤销回执和回收回执观察清理概况，没有“失效后仍查回执”的后门。协作取消只保证向 handler 发出取消信号并按其配合程度退出，不保证回滚已发生的副作用、不强制终止阻塞/忽略取消的 Python 线程；超时/取消回执不能当作未执行证明。`TaskAuthorization`、任务记录与撤销状态仅保存在管理器内存；SQLite 不存储授权/权限绑定，仍只存运行时占用的 `request_id/tool_id/fingerprint/phase/outcome_code`，重启后旧授权对象、任务记录与内存任务所有权标记消失，新管理器/新授权不能辨识旧授权；受管任务碰撞 SQLite 已有行时返回 `REQUEST_CONFLICT` 而不接管旧摘要/Unknown，SQLite 行保持原样且不自动重放。原始 `Authorization` 的旧 SQLite 摘要/Unknown 查询与重试语义保持兼容（旧任务或原始调用可看到无正文的终态摘要/Unknown，但仍不重放 handler）；`TaskAuthorization` 不继承该回退。

### 异步资源治理与保留边界（P1）

资源治理全部为宿主可选构造参数与主动方法，默认值保持旧行为不变：

- `max_terminal_history: int | None = None`：保留完整重数据（规范化参数快照与结果正文）的最近终态任务数量上限（`0` 合法，表示尽快回收所有可回收的终态任务正文）。达到上限时仅回收**符合安全条件**的较旧终态任务：管理器保留 `request_id/tool_id/plugin_id/fingerprint/grant_id`（`fingerprint` 为规范化参数 SHA-256 定长摘要）、终态 `status/code/message`、完成顺序与绑定关系，把 `normalized_arguments` 清空，并把管理器回执替换为 `status="terminal_summary"`、保留原终态 `code`、固定回收摘要 `message`、`result=None` 的终态摘要。运行时阶段仅当该异步任务确实是运行时执行记录的创建者（独立不透明 owner token 完全匹配）、记录已终态且无并发直调等待者（`record.waiters == 0`）时立即压缩对应 `_requests` 记录：清空 `handler_result` 与 `receipt.result`，并将回执同样替换为 `terminal_summary/<原终态码>`、`result=None`、回收摘要文案；若确属该所有者且仅因存在并发直调等待者（`record.waiters > 0`）而无法立即压缩，运行时在该记录上登记 `compaction_pending`，等最后一个实际等待者取得完整结果深拷贝并在运行时锁内释放等待计数时自动完成延期压缩（不反向调用管理器；非所有者或未请求回收不会登记该状态）。运行时内存指纹存定长摘要，不保留 canonical 参数明文，结果正文与参数快照回收后不再保留。运行时在记录终结时同时清理 `handler_result`、`execution_guard` 与取消回调列表，空闲工作线程清除 `receipt/record/token` 局部引用；授权守卫与任务所有权都是独立 token（前者只弱引用管理器），关闭后的管理器不会因长寿运行时或已回收任务被强引用保活。查询/重复命中返回 `TaskStatus.reclaimed=True`、`result_available=False`、`status="terminal_summary"`、保留原 `code`、`receipt.result=None`，不重放 handler。当前排队/运行中任务、`state="terminal"` 但尚未完成清理（处理线程未退出、取消回调未返回、`cleaned=False`）的任务、正被 `wait_task` 等待的任务（`waiters>0`）一律不回收，可能使完整终态记录暂时超过该数值；这些任务在清理完成/等待者返回后重新评估。
- `max_tracked_tasks: int | None = None`：任务记录总容量（含排队、运行、清理中与终态最小墓碑）。新 `request_id` 在容量已满时明确拒绝为 `rejected/CAPACITY_EXCEEDED`（`accepted=False`），不预留 ID、不调用运行时/处理函数、不进入队列；已有 `request_id` 的合规重复/冲突查询仍先按规则处理，不会被容量拒绝误判。回收只清重数据、不删除墓碑，因此不会释放 `max_tracked_tasks` 容量、也不会静默淘汰幂等保护；没有隐式 LRU/TTL 清理。默认 `None` 无此上限。
- `reclaim(keep_terminal: int = 0) -> ReclaimReceipt`：宿主主动回收接口。`keep_terminal` 必须是非负整数（布尔/负数/其他类型抛 `ValueError`），保留最新 `keep_terminal` 个未回收终态记录完整数据（若配置了 `max_terminal_history`，有效保留数为两者较小值），其余符合安全条件的终态记录执行上述压缩；跳过排队/运行中、清理中、有等待者的任务并计数。每个异步任务（**包括普通 `Authorization` 任务**）拥有独立不透明 owner token，只有真正创建运行时 `_requests` 执行记录的任务才持有匹配 token：纯缓存命中、同 ID 不同参数冲突、受管任务所有权冲突、排队时被取消（未进入运行时）、跨管理器同 ID、以及同步直调/JSON 创建的记录都不属于该任务；对这些记录调用 `reclaim` 时不会清空他人结果、独立直调原有缓存或其他请求，`compacted_runtime_requests` 不增加，也不会登记延期压缩（`compacted_tasks` 仍统计管理器自身任务记录的压缩数，二者可不同）。回执字段：`status`/`code`（`RECLAIMED`）/`message`、`compacted_tasks`、`compacted_runtime_requests`（本次调用**立即**压缩成功的运行时条目数；非所有者、SQLite 摘要/占位已不在内存缓存或存在并发直调等待者时为 `0`）、`deferred_runtime_requests`（确属该所有者、本次已请求且仅因存在直调等待者而登记延期压缩的运行时条目数；延期完成发生在运行时内部，不增加原回执的即时计数）、`skipped_active_tasks`、`skipped_cleaning_tasks`、`skipped_waiter_tasks`。回收不会取消、唤醒或修改活动/在清理/等待回执任务，不会删除 SQLite 历史行，也不会伪造终态证据。
- `stats() -> GovernanceStats` 与 `maintain() -> GovernanceStats`：`stats` 返回当前可观察计数与容量：`tracked_tasks`（管理器全部任务记录数，含排队/运行/清理/终态墓碑）、`queued_tasks`、`running_tasks`、`cleaning_tasks`（`state="terminal"` 且 `cleaned=False`，即回执已定但真实线程/取消回调仍在清理）、`terminal_tasks`（全部终态记录，含清理中与已回收）、`waiting_tasks`（当前至少有一个 `wait_task` 等待者登记的记录数，`waiters>0`；等待者未返回前相关任务不回收）、`reclaimed_tasks`（管理器已压缩的终态墓碑数）、`full_terminal_tasks`（终态但未压缩的管理器记录数，含清理中/等待者，可能暂时超过 `max_terminal_history`）、`active_dispatches`（占用的执行槽数，含仍在清理的槽）、`max_concurrency`、`max_queue_size`、`max_terminal_history`、`max_tracked_tasks`、`runtime_cached_requests`（当前运行时实例内存 `_requests` 条目数，含直接 sync/JSON 调用、异步调用和已压缩摘要记录；SQLite 占位失败已移除的请求不计；在管理器锁内读取，但直接运行时调用仍可并发变化，因此不是跨对象事务快照）、`runtime_pending_compactions`（运行时中已由所有者请求、等待最后一个直调等待者释放后自动压缩的待压缩记录数）、`active_grants`（未撤销未到期授权数）、`revoked_grants`（已撤销授权数）、`expired_grants`（已到期且未撤销授权数）。`maintain` 处理到期授权、执行自动终态历史上限并通知等待者。`GovernanceStats.to_dict()`、`ReclaimReceipt.to_dict()`、`GrantRevocationReceipt.to_dict()` 均为 UTF-8 JSON 兼容字典。
- **内存与 SQLite 保留边界（如实区分）**：以上限制只约束管理器任务记录与对应运行时 `_requests` 内存缓存中的**重数据**，不是进程硬内存上限：最小墓碑（每任务一条定长指纹/摘要）与 `_requests` 缓存条目不会自动删除；保留完整数据的任务其参数/结果体积不设字节上限；授权表、历史墓碑与 SQLite 行均不随 `reclaim` 减少；不合作线程/最终死锁等待仍可能长期占槽。回收后不再保留原始参数明文或结果正文；管理器/运行时内存指纹都是规范化参数 SHA-256 定长摘要（与 SQLite 同一算法、不二次散列），但最小墓碑、固定错误/摘要文案与运行时常量仍占用内存。SQLite 存储只保存 `request_id/tool_id/fingerprint/phase/outcome_code`，从不保存结果正文；管理器回收和撤权/到期**不会删除、改写或伪造 SQLite 行**，SQLite 的 `terminal`/`claimed`（Unknown）历史保持原样。纯内存运行时没有跨重启保留，管理器任务/授权/回收后的墓碑在重启后消失；SQLite 运行时的清理只影响当前实例 `_requests` 内存缓存，不影响数据库行。治理不会改变运行时幂等保护：回收、撤权、到期、重启、取消、超时、失败或 Unknown 都不会自动重放处理函数；回收后的运行时内存同步/JSON 重复命中明确返回 `terminal_summary/<原终态码>`、`result=None`（不伪装普通 `ok/null`）；同一管理器内回收后的墓碑仍拒绝重复执行与参数冲突，SQLite 已持久化的终态/Unknown 继续阻止重放；受管任务碰撞已有行返回 `REQUEST_CONFLICT`（不读取旧摘要/Unknown），旧 `Authorization` 任务仍保留原有 `terminal_summary`/Unknown 摘要语义。
- **锁顺序与线程边界**：管理器持有锁的顺序固定为管理器 `_cond` → 运行时 `_cond`（提交校验、回收压缩、统计计数）；运行时从不在持有自身 `_cond` 时调用授权守卫或回调管理器（守卫在无运行时锁时调用，token 弱引用管理器），不形成反向锁链；延期压缩完全在运行时锁内由最后一个等待者释放路径完成，不回调管理器。每个管理器固定创建 `max_concurrency` 个执行工作线程、`max_concurrency` 个取消派发线程与 1 个到期监控线程（均为守护线程，随 `shutdown` 通知回收并纳入有界 join）；授权、到期、回收、容量治理和统计不会按任务或调用次数新建线程。关闭后生命周期监听移除、固定线程退出、不再持有管理器强引用（独立不透明 token 不再强引用任务对象或管理器），关闭后的管理器可被 GC 回收；等待者先在运行时锁外取得完整结果深拷贝，再在运行时锁内释放等待计数并执行已登记的延期压缩，清理中线程/任务在 `cleaned` 前不会被回收。

## 声明式版本化 Manifest 与受控加载（宿主 API）

```python
from tools_runtime import (
    ManifestHookBinding, ManifestLoader, ManifestPluginBinding,
    ManifestToolBinding,
)

binding = ManifestPluginBinding(
    plugin_id="synthetic.manifest",
    plugin_version="1.0.0",
    tools={
        "echo": ManifestToolBinding(
            tool_id="synthetic.echo",
            permissions=frozenset({"synthetic.run"}),
            handler=echo_handler,
        ),
    },
    hooks={
        "start": ManifestHookBinding("on_start", on_start),
    },
)
loader = ManifestLoader(runtime, max_manifest_bytes=65536, max_depth=32)
receipt = loader.load_manifest(manifest_json_text_or_bytes, binding)
runtime.start_plugin("synthetic.manifest")  # 加载与启动分离
```

- **Manifest 结构（版本 1）**：顶层严格字段 `manifest_version`（整数 `1`）、`plugin`（`id`、`version`）、`compatibility`（`runtime_api_min`、`runtime_api_max`，必须覆盖 `RUNTIME_API_VERSION=1`）、`tools` 非空数组、可选 `hooks`（`on_start`/`on_disable`/`on_uninstall`）；任何未知字段、缺失字段、重复键（含嵌套）、非有限数、非法 UTF-8/代理码位、超字节/深度上限均拒绝。插件与绑定版本采用 `MAJOR.MINOR.PATCH` 无前导零格式；工具声明字段为 `id`、`description`、`binding`、`permissions`（唯一合法权限标识数组）、`parameters`（与目录相同的完整描述符：顶层 `type: "object"`、`unknown_fields: "reject"`、`fields` 映射；嵌套支持 `required`、`choices`、边界、长度、`items`、`fields` 及对象 `unknown_fields: "reject"`）、可选 `default_timeout_s`（默认 5.0）。工具 ID 重复、非法参数约束或越界超时返回 `INVALID_MANIFEST`；`manifest_version` 非 1 整数返回 `UNSUPPORTED_MANIFEST_VERSION`；运行时不兼容返回 `INCOMPATIBLE_RUNTIME`。
- **宿主白名单与不可篡改性**：`ManifestPluginBinding` 是宿主显式提供的可信白名单，固定插件 `plugin_id`/`plugin_version`、每个工具绑定键对应的 `ManifestToolBinding(tool_id, permissions, handler)` 以及 `ManifestHookBinding(stage, hook)`（`stage` 必须是 `on_start`/`on_disable`/`on_uninstall`）。清单只能以标识字符串引用这些键；插件身份/版本、工具 ID、权限集合必须与宿主绑定完全一致，否则返回 `BINDING_MISMATCH`。清单工具不能重复引用同一工具绑定键，宿主白名单不能以两个绑定键指向同一 `tool_id`；钩子绑定在宿主白名单中同一生命周期阶段只能出现一次。清单 `hooks` 必须与宿主提供的钩子阶段一一对应：每个宿主声明的钩子阶段都必须在清单中出现且绑定到同阶段键，不能调换阶段、复用同一键或省略（换阶段/复用/漏配返回 `BINDING_MISMATCH`）；宿主绑定自身非法、阶段重复或同一工具 ID 歧义绑定返回 `INVALID_BINDING`。宿主 `hooks` 为空且清单省略/使用空 `hooks` 时支持无钩子插件，不执行任何钩子。实际注册的身份、权限、处理函数、阶段与钩子取自宿主绑定，清单不能扩大/缩小/替换权限、身份、工具绑定或钩子阶段；未知字段如 `module`/`path`/`command`/`handler`/`authorization` 一律拒绝。加载器不读取文件路径、不导入模块、不执行命令、不做动态加载；只处理传入的 JSON 文本/字节和宿主提供的 Python 可调用对象。
- **清单声明字段与来源可信要求**：工具的描述（`description`）、参数约束（`parameters`）与默认超时（`default_timeout_s`）由清单声明并直接生效（例如进入工具目录、参数校验和默认超时），宿主绑定只固定插件/工具身份、权限、handler 与钩子阶段/函数，并不固定这些字段。宿主必须保证清单来源的完整性与可信性（例如仅从受信任的只读包/受控本地来源读取、发布前审查，或在本地尖刺之外校验签名/摘要）；被篡改的清单即使不能替换 handler、权限或身份，也可能放宽参数约束、修改默认超时或描述。`ManifestLoader` 只做严格语法、结构和绑定一致性校验，不做来源认证或签名校验。Manifest 与 JSON v1 均不提供任务授权颁发/撤销或异步任务管理：清单中的 `authorization` 等未知字段仍被拒绝，消息不能创建、扩展或代替 `TaskAuthorization`；所有任务授权只能由宿主 Python API 调用管理器颁发与管理。
- **加载与启动、原子性**：`load_manifest` 只校验并注册插件，返回 `ManifestReceipt(status, code, message, plugin_id, plugin_version, state, tools)`，成功为 `MANIFEST_LOADED` 且状态 `registered`，不会自动启动；宿主随后复用 `runtime.start_plugin`、`disable_plugin`、`uninstall_plugin`、目录与回执。任何解析/校验/绑定错误及运行时插件或工具 ID 冲突都在注册前或运行时原子检查中拒绝，不留下半注册；已占用冲突返回 `PLUGIN_ALREADY_REGISTERED`/`TOOL_ALREADY_REGISTERED`。校验失败不占用插件/工具 ID，之后可用相同 ID 重新加载合法清单。管理入口仅宿主 Python API；JSON v1 不提供 Manifest 加载或异步任务管理操作，也不会从不可信消息读取授权。

## 超时、取消与可信假设

默认超时、调用覆盖 `timeout_s` 与 `cleanup_grace_s` 统一要求为正值、有限且不超过 `threading.TIMEOUT_MAX`。非法默认超时使声明返回 `INVALID_DECLARATION`，非法调用覆盖返回 `INVALID_REQUEST`，非法 `cleanup_grace_s` 在构造运行时抛出 `ValueError`；这些校验都在请求认领/记录创建前完成，等待时长在进入 `Condition.wait` 前也会截断到该安全上限。截止时间在认领请求时确定；worker 在锁内检查启动前是否已到截止时间（已到则不调用处理函数），并在锁内记录完成时再次检查。即使 worker 先于调用线程拿到锁，过了 deadline 的启动或完成也只会得到 `TIMEOUT`，不会返回 `OK`。

处理函数在后台守护线程执行。超时、上游 `CancellationToken.cancel()` 或插件停用/卸载会设置取消原因并触发发给处理函数的令牌。处理函数可通过 `is_cancelled`、`wait(timeout)`、`raise_if_cancelled()`（抛出 `ToolCancelled`）协作退出，并在 `finally` 中清理。运行时会等待处理函数结束至多 `cleanup_grace_s`，然后写入终态回执/持久终态并移除活动记录；所有等待者都会在占位完成、终态写入失败或存储错误后退出。

取消边界：只有处理函数协作检查令牌才能保证及时清理和停止。超时/取消回执不保证已发生的副作用被回滚；若处理函数忽略令牌，运行时无法强制终止 Python 线程，回执可能在处理函数仍运行时返回，之后仍可能发生迟到副作用。生命周期停用/卸载会先拒绝新调用，向在途调用发送 `PLUGIN_STOPPED` 取消，等待在途回执落定后再执行钩子。插件、钩子和数据库写入方均为同进程/本机可信代码，不提供沙箱、权限隔离、资源配额或恶意代码防护；声明校验、异常捕获和存储校验用于保持接口一致与回执安全，不是安全边界。

## 限制与未验证项

- 已在本机 Python 3.12 与 3.15 验证；未验证其他 Python 版本、其他平台、网络文件系统或跨主机的 SQLite 锁行为。未做崩溃掉电、磁盘满、性能/压测和不可信插件隔离验证。
- 不提供跨数据库、跨重启自动对账、分布式 exactly-once 或 Unknown 自动解决；不会自动重放 `unknown`，也不会因过期自动接管占用。数据库损坏/不可信时拒绝执行，不静默退回内存。
- 不持久化插件声明/注册表，只持久化请求占用与状态摘要；每个新实例需自行注册/启动工具后才可调用或查询。不持久化结果正文，摘要回执不能替代原始结果。
- JSON 接口是进程内 T 实验适配层，不是正式 Core/DSH/JSON-RPC 协议；未验证真实 IPC/传输层、跨进程认证、模糊测试/性能压测或与 A/核心策略的集成。
- 异步任务管理器只管理经其提交的任务，不同步限制同一运行时上的直接 `invoke` 调用并发；任务记录与授权状态只在管理器内存中，队列、任务记录、撤销/到期状态与授权跨重启丢失。默认配置保留完整终态历史；可选的 `max_terminal_history`、`max_tracked_tasks` 与 `reclaim` 只约束管理器/对应运行时内存缓存中的任务条目与终态重数据，不是进程硬内存上限：最小墓碑、运行时 `_requests` 条目、授权表与 SQLite 行不会自动删除，保留完整数据的任务正文大小不设字节上限，内存参数比较指纹恒为定长 SHA-256 摘要且回收后不再保留原始参数/结果正文，清理中/等待中的终态任务可能暂时超过 `max_terminal_history`，存在运行时并发直调等待者时对应正文在最后一个等待者取得深拷贝后自动延期压缩。不合作处理线程或阻塞的取消回调无法被强制终止，超时/取消/撤权/到期/关闭只返回有界回执并隔离占用的并发槽，不会回滚已发生副作用或自动重放；不提供业务调度、优先级或用户策略。
- 任务授权的到期判定依赖管理器单调/注入时钟与调度时机，自定义时钟需要宿主推进后调用 `maintain()` 或管理器 API；不提供墙钟到期、跨重启授权撤销、SQLite 授权绑定、管理员回执查询后门、强制线程终止或副作用回滚。回收后的最小墓碑仍永久占用管理器内存并计费 `max_tracked_tasks`；`TaskAuthorization` 查询不读取 SQLite/运行时旧摘要，而原始 `Authorization` 旧调用仍保留原有权限/摘要查询语义，两者边界如上。未做多进程/多管理器共享同一运行时的授权/回收并发压测、超大结果体积压测或恶意插件资源耗尽验证。
- Manifest 是单一插件声明文件，不提供安装仓库、文件读取、签名/信任链、多文件事务或跨重启插件注册持久化；兼容性仅校验 `manifest_version=1` 与显式 `runtime_api_min/max` 范围，宿主绑定必须由可信代码提供并自行保管。未做不可信清单模糊测试、性能/压测或真实产品插件生态集成验证。
- 未接入 A 的调用决策、认知或产品流程；调用时机、是否换新 `request_id` 及副作用对账完全由上游决定。未涉及真实桌面、系统权限、网络或其他外部副作用，示例与测试仅使用临时文件、SQLite 临时库和合成计数。
