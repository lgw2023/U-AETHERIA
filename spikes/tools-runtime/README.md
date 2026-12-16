# tools-runtime 执行机制尖刺

独立、零外部依赖的 Python 标准库实现，全部文件位于 `spikes/tools-runtime/`。只负责执行机制：工具注册、权限声明、严格参数校验、同步/异步调用回执、超时/取消、幂等去重、插件生命周期、声明式 Manifest 受控加载，以及显式启用的本地 SQLite 持久占用与只读回执查询；另提供 T 系列实验性的进程内版本化 JSON 接口适配器与只读工具目录。不决定何时或是否使用工具，也不接入现有产品。默认 `ToolRuntime()` 仍是纯内存实现，不触碰磁盘。

## 运行与测试

在仓库根目录执行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/durable_example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/interface_example.py
PYTHONDONTWRITEBYTECODE=1 python3 spikes/tools-runtime/p0_example.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s spikes/tools-runtime/tests -v
```

- `example.py`：纯内存完整生命周期与调用示例。
- `durable_example.py`：在隔离临时目录中用 SQLite 展示同实例重试、重开后摘要查询/重试、权限拒绝、冲突，以及真实子进程发生合成计数后崩溃时保持 `unknown` 且不重复执行；退出时自动清理临时目录。
- `interface_example.py`：纯内存 JSON 接口演示，串起目录发现、调用、重复、查询、撤权、伪造授权拒绝与停用；不涉及磁盘、网络或真实副作用。
- `p0_example.py`：纯内存串联 Manifest 声明加载/拒绝/启动、异步提交/排队/队满/取消/查询/重复/撤权/关闭、插件停用与卸载；不涉及磁盘、网络或真实副作用。
- 测试共 67 项：原有 53 项保持通过；新增 10 项异步任务（FIFO、并发、队满、快照、重复/冲突、权限、缺失/错工具安全回退、阻塞取消回调、取消/超时/不合作线程、停用/卸载/重启代际、关闭、SQLite 重启）与 4 项 Manifest（严格校验、绑定白名单、钩子阶段契约、无钩子插件、原子拒绝、冲突与生命周期）。测试和示例只使用 `tempfile.TemporaryDirectory()`、合成计数与无害内存数据，不访问网络、私有数据或真实桌面。已在本机 Python 3.12 与 3.15 运行；其他版本/平台未验证。

## 文件

- `tools_runtime/schema.py`：`ParamSpec`、严格参数校验、规范化指纹与 JSON 结果快照。
- `tools_runtime/models.py`：请求、授权、取消令牌、插件/工具声明、回执与 `ReceiptQuery`。
- `tools_runtime/runtime.py`：注册、生命周期、调用、超时取消、幂等记录、持久调用与只读查询。
- `tools_runtime/json_strict.py`：JSON 接口与 Manifest 共用的严格 UTF-8/JSON 解析上限（大小、深度、重复键、非有限数）。
- `tools_runtime/async_tasks.py`：宿主侧异步任务管理器（有界 FIFO、固定并发槽、状态/取消/关闭与不合作线程占槽）。
- `tools_runtime/manifest.py`：版本化 Manifest 严格校验、宿主白名单绑定与受控注册。
- `tools_runtime/store.py`：显式 SQLite 存储后端、schema/行校验与错误分类。
- `tools_runtime/interface.py`：只读目录、严格 JSON 解析与版本化进程内接口适配器。
- `example.py` / `durable_example.py` / `interface_example.py` / `p0_example.py`：内存示例 / 本地恢复示例 / JSON 接口示例 / Manifest+异步综合示例。
- `tests/test_tools_runtime.py`：原 25 项内存与并发回归。
- `tests/test_durable_*.py`、`tests/durable_child.py`、`tests/durable_test_support.py`：持久化、查询、故障、路径/编码回归与真实子进程测试。
- `tests/test_interface_*.py`：目录快照、权限/生命周期过滤、严格解析拒绝与适配器语义测试。
- `tests/test_async_tasks.py`：异步队列、并发、快照、权限、取消/超时/关闭、生命周期与持久化回归。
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

`status/code`（内存及持久执行）：`ok/OK`、`denied/PERMISSION_DENIED`、`invalid/INVALID_REQUEST` 或 `INVALID_ARGUMENTS`、`not_found/TOOL_NOT_FOUND`、`unavailable/TOOL_UNAVAILABLE`、`conflict/REQUEST_CONFLICT`、`failed/TOOL_FAILED`、`timeout/TIMEOUT`、`cancelled/CANCELLED` 或 `PLUGIN_STOPPED`。持久模式另有：`terminal_summary/<已存终态码>`、`unknown/OUTCOME_UNKNOWN`（已有持久占用但无可信终态）、`unknown/TERMINAL_WRITE_FAILED`（本实例已执行但终态写入失败）、`storage_error/STORAGE_UNAVAILABLE` 或 `STORE_UNTRUSTED`（认领/读取失败，未执行）。

`LifecycleReceipt` 固定字段：`plugin_id`、`status`、`code`、`message`、`state`、`tools`；`status` 为 `ok` 或 `error`，`to_dict()` 将 `tools` 转为列表。

只读查询返回 `ReceiptQuery`，固定字段：`request_id`、`tool_id`、`state`、`status`、`code`、`message`、`result_available`（始终为 `False`，不携带结果正文）。`state` 可为：`terminal`（`status/code` 为原终态摘要）、`unknown`（无可信终态）、`not_found`（该工具下无记录，含同 ID 属于其他工具的情况）、`denied`、`tool_not_found`、`tool_unavailable`、`invalid_request`、`storage_error`（`code` 为 `STORAGE_UNAVAILABLE` 或 `STORE_UNTRUSTED`）。跨实例重试终态请求返回 `status="terminal_summary"` 与已存终态 `code`，`result=None`，明确区别于原实例首次返回的成功结果。

## 权限、校验与内存幂等

调用顺序固定为：请求信封与超时校验 → 工具存在且插件 `running` → 授权检查 → 参数严格校验 → 本地幂等查表 →（显式持久化时）持久占用。授权必须为合法结构的 `Authorization`；缺失、非该类型、结构畸形或无所需权限一律 `PERMISSION_DENIED`，默认拒绝，畸形授权即使面对零权限工具也拒绝。权限、参数、工具可用性失败不会创建幂等记录、不会持久占用，也不会执行处理函数。

默认内存模式的幂等范围仅限当前 `ToolRuntime` 实例的内存生命周期。键为全局 `request_id`；请求指纹为 `(tool_id, 规范化参数 JSON)`，授权、超时和取消令牌不参与指纹，但每次调用仍先做当前权限与可用性检查：

- 相同键、相同指纹且已完成（含失败、超时、取消）：返回等价的终态回执（成功结果使用新的隔离副本），不再次执行。
- 相同键、相同指纹且仍在途：同实例并发调用等待首个执行结束并复用其回执，不再次执行；并发重复调用自身的 `timeout_s`/`cancel_token` 不改变首个执行的控制。
- 相同键、不同工具或不同参数：立即返回 `REQUEST_CONFLICT`，不执行，也不会干扰在途的首个调用。
- 无权限、工具未运行或已卸载时不返回缓存结果，分别得到权限/可用性/未找到回执；缓存不能绕过权限或生命周期检查。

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

manager = AsyncTaskManager(
    runtime,
    max_concurrency=2,       # 1..256，固定工作线程数
    max_queue_size=16,       # 正整数，等待队列上限
    shutdown_timeout_s=1.0,  # 关闭等待上限
)
submitted = manager.submit_task(
    ToolRequest("req-1", "demo.echo", {"text": "hi"}),
    Authorization.of("demo.write"),   # 仅宿主显式传入
    timeout_s=None,                   # 可选执行超时覆盖
)
status = manager.query_task("req-1", "demo.echo", Authorization.of("demo.write"))
status = manager.wait_task("req-1", "demo.echo", Authorization.of("demo.write"), timeout_s=2.0)
cancelled = manager.cancel_task("req-1", "demo.echo", Authorization.of("demo.write"))
shutdown = manager.shutdown(timeout_s=1.0)
```

- **提交与快照**：`submit_task` 非阻塞。校验请求标识、宿主显式 `Authorization`、超时、工具/插件当前 `running`、权限与参数；提交时复制规范化参数、选定超时、宿主授权、所需权限快照及插件代际（generation）。执行时由运行时重新校验工具可用性、权限、参数与插件代际。拒绝不占用 `request_id`/队列/线程：`TaskStatus.state="rejected"`，`accepted=False`，保留稳定 `code`（`INVALID_REQUEST`、`INVALID_ARGUMENTS`、`PERMISSION_DENIED`、`TOOL_NOT_FOUND`、`TOOL_UNAVAILABLE`、`REQUEST_CONFLICT`、`QUEUE_FULL`、`SHUTTING_DOWN`）。
- **FIFO、队列与并发**：固定 `max_concurrency` 个守护工作线程从有界 FIFO 队列取任务，不为每次提交新建管理线程；未完成任务总数上限为 `max_concurrency + max_queue_size`，并发槽全忙时等待队列最多 `max_queue_size`。队满明确返回 `QUEUE_FULL`，不调用处理函数。管理锁只在入队、状态转换和队列操作时短持，绝不在处理函数运行期间持有。
- **重复与冲突**：管理器已知的相同 `request_id`、相同工具与规范化参数指纹返回当前状态且 `accepted=True, duplicate=True`，不新增队列项、不重复执行；相同 `request_id` 不同工具/参数立即拒绝为 `REQUEST_CONFLICT`。与同步调用或 SQLite 已有占用的同键语义继续由运行时幂等/冲突/摘要机制决定。处理函数异常返回脱敏的 `failed/TOOL_FAILED` 终态回执，不重复执行。
- **状态与权限**：`TaskStatus` 含 `request_id`、`tool_id`、`state`（`queued`/`running`/`terminal`/`rejected`/`denied`/`not_found`/`tool_not_found`/`tool_unavailable` 或运行时查询状态）、`status`、`code`、`message`、`accepted`、`duplicate`、`cancel_requested`、`result_available`、`receipt`（终态回执副本或 `null`）。`query_task`/`wait_task`/`cancel_task` 只在请求的 `tool_id` 与本管理器任务记录精确匹配时按任务权限快照鉴权：无权返回 `denied/PERMISSION_DENIED` 且不带任务详情或回执；`tool_id` 不匹配或本管理器没有该 `request_id` 记录时，绝不使用另一工具的权限判断存在性，而是以 `(request_id, 请求 tool_id, 显式 authorization)` 安全回退到只读 `runtime.query_receipt`（按请求工具当前可用性/权限得到 `denied`/`not_found`/`tool_not_found`/`tool_unavailable`/`terminal`/`unknown`/`storage_error` 摘要，不带正文、不等待、不修改或取消任何任务）。因此未提交、队满拒绝、错工具、缺权限以及仅 SQLite 有记录时取消都只是安全回退，不会出现缺失索引异常、误取消或泄露后来提交的新任务详情。`wait_task` 等待到终态或 `timeout_s` 到期，到期返回当前非终态快照且不取消任务。管理器保留终态任务记录与完整回执副本（`ok` 全量回执 `result_available=True`，返回时深拷贝）直到管理器对象销毁，不做自动清理。
- **取消与生命周期**：排队任务取消立即移出队列并进入 `terminal/cancelled/CANCELLED`，释放队列容量；运行中取消设置 `cancel_requested=True`，`cancel_task` 非阻塞返回当前状态，并把取消回调派发到管理器启动时固定的取消工作线程（最多 `max_concurrency` 个，随管理器关闭回收，不按调用/关闭次数无限建线程）。停用或卸载插件时，管理器立即将对应排队任务原子取消为 `terminal/cancelled/PLUGIN_STOPPED`，运行中任务由运行时 `_stop_in_flight` 取消；插件代际守卫保证已取出但尚未进入运行时的旧任务在停用/重启后返回 `PLUGIN_STOPPED` 而绝不执行，卸载后工具不存在也不会执行旧任务。任务记录在插件停用/卸载后仍可按权限快照查询既有终态。
- **不合作/阻塞回调与并发上限**：运行时的超时/取消回执可能先于不合作处理线程退出返回；插件的 `context.cancellation.add_callback(...)` 也可能阻塞同步取消回调链。管理器的并发槽会一直占用到真实运行时处理线程退出（`worker_exited`）且已排队的取消回调派发返回（`cancel_done`），因此阻塞回调或未退出线程都不会让槽位提前释放、实际执行线程数突破 `max_concurrency`。此时任务可先显示 `TIMEOUT`/`CANCELLED` 终态，但对应槽位被隔离，后续任务保持在队列中；处理线程退出且回调放行后槽位自动恢复。不会强制杀死 Python 线程。
- **有界关闭**：`shutdown(timeout_s=None)` 幂等；先建立 deadline，再关闭提交、取消全部排队任务，并在管理锁内为运行中任务设置 `cancel_requested=True`、排入固定取消工作线程异步执行取消回调，绝不在关闭调用线程同步执行可能阻塞的插件回调。`ShutdownReceipt` 字段：`status`（`ok`/`timeout`）、`code`（`SHUTDOWN_COMPLETE`/`SHUTDOWN_TIMEOUT`）、`message`、`canceled_queued`、`canceled_running`、`unfinished_tasks`、`lingering_workers`。`unfinished_tasks` 是尚未收尾的活动执行槽；`lingering_workers` 统计处理线程未退出、取消回调派发未返回或任务仍 `running` 的滞留项。取消回调阻塞时在期限内返回 `SHUTDOWN_TIMEOUT`（`cancel_requested` 仍准确为真）；回调放行后可再次调用 `shutdown` 有界等待任务/线程收尾并返回 `SHUTDOWN_COMPLETE`。关闭移除生命周期监听，重复调用不再派生线程。
- **SQLite 重启与 Unknown**：异步任务复用运行时持久占用/终态写入；新运行时/管理器提交相同 `request_id` 时由 SQLite 返回 `terminal_summary` 不重放，不同参数返回 `REQUEST_CONFLICT`，已有 `claimed` 占用返回 `OUTCOME_UNKNOWN`；`query_task` 无内存记录时回退只读查询得到摘要/Unknown。排队任务和任务记录不落库，重启后不会恢复或执行旧队列。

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
- **清单声明字段与来源可信要求**：工具的描述（`description`）、参数约束（`parameters`）与默认超时（`default_timeout_s`）由清单声明并直接生效（例如进入工具目录、参数校验和默认超时），宿主绑定只固定插件/工具身份、权限、handler 与钩子阶段/函数，并不固定这些字段。宿主必须保证清单来源的完整性与可信性（例如仅从受信任的只读包/受控本地来源读取、发布前审查，或在本地尖刺之外校验签名/摘要）；被篡改的清单即使不能替换 handler、权限或身份，也可能放宽参数约束、修改默认超时或描述。`ManifestLoader` 只做严格语法、结构和绑定一致性校验，不做来源认证或签名校验。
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
- 异步任务管理器只管理经其提交的任务，不同步限制同一运行时上的直接 `invoke` 调用并发；终态任务记录保留在管理器内存中且无自动清理/持久化，队列与任务记录跨重启丢失。不合作处理线程或阻塞的取消回调无法被强制终止，超时/取消/关闭只返回有界回执并隔离占用的并发槽，不会回滚已发生副作用或自动重放 Unknown；不提供业务调度、优先级或用户策略。
- Manifest 是单一插件声明文件，不提供安装仓库、文件读取、签名/信任链、多文件事务或跨重启插件注册持久化；兼容性仅校验 `manifest_version=1` 与显式 `runtime_api_min/max` 范围，宿主绑定必须由可信代码提供并自行保管。未做不可信清单模糊测试、性能/压测或真实产品插件生态集成验证。
- 未接入 A 的调用决策、认知或产品流程；调用时机、是否换新 `request_id` 及副作用对账完全由上游决定。未涉及真实桌面、系统权限、网络或其他外部副作用，示例与测试仅使用临时文件、SQLite 临时库和合成计数。
