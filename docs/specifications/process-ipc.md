# 进程与 IPC 规范

**状态：Proposed；具体传输协议由 Spike A 与 macOS Host 原型决定。**

## 1. 进程职责

| 进程/组件 | 职责 | 权威数据 |
|---|---|---|
| Desktop Main | 窗口、单实例、OS 生命周期、权限入口、子进程监督 | 无角色业务写入权 |
| Renderer | UI、Live2D 展示、用户输入 | 仅 UI 状态 |
| Companion Core | 领域服务、权限策略、SQLite、事件和 API | 唯一角色业务写入者 |
| Companion DSH | Agent、模型、工具和插件执行 | DSH 自身执行轨迹 |
| Perception Provider | OS 观察、截图采集、输入事件归一化 | 原始观察临时数据；授权摘要交 Core |
| iPhone Client | 前台交互、缓存、离线草稿 | 本地缓存和草稿 |

逻辑模块不要求一模块一进程。进程拆分必须有权限隔离、故障隔离或平台 API 的明确理由。

## 2. IPC 传输待验证项

候选方案：
- HTTP/REST loopback：易调试、可复用 OpenAPI；需处理本机认证和端口占用。
- Unix Domain Socket：本地访问控制较明确；需验证 Electron/Python/Swift 跨语言支持。
- stdio RPC：适合父子进程生命周期绑定；需定义 framing、日志隔离和流式背压。

Spike A 必须比较启动时间、流式传输、崩溃恢复、安全性、跨语言实现成本和可诊断性。最终选择记录在 ADR，不在本文件预先假定。

## 3. 通用 RPC Envelope

请求建议字段：
- `protocol_version`
- `request_id`（稳定请求 ID）
- `correlation_id`
- `method`
- `deadline_at`
- `payload`

响应建议字段：
- `protocol_version`
- `request_id`
- `status`
- `result` 或结构化 `error`
- `server_instance_id)

流式响应必须包含稳定 stream/turn ID 和单调 sequence。重连后通过查询状态恢复，不假设旧连接仍有效。

## 4. 安全约束

- Renderer 只能通过窄接口调用 Main preload；禁止暴露任意 Node、shell、文件系统或凭据访问。
- Main 与 Core 握手使用一次性随机凭据或 OS 可验证身份；凭据不得写入日志。
- Core 默认只监听 loopback 或受控本地 socket；局域网访问只能由 Pairing Service 显式开放。
- IPC 方法采用 allowlist；每个方法声明权限、输入上限和副作用等级。
- 不能接受任意文件路径、任意 DSH profile 路径或 Provider secret。
- 每个请求校验 owner/character/device scope 和当前 permission_version。
- 插件不得直接连接 Core 私有数据库。

## 5. 生命周期与恢复

Main 启动顺序、Core Ready、DSH 可用状态和 Renderer 可交互状态必须分别表示。Core Ready 不代表 DSH/Avatar/Perception Ready。

- 子进程启动超时：记录诊断并进入 Degraded/Failed，不无限重启。
- 重启采用退避和次数上限；循环崩溃进入人工恢复状态。
- 关闭时停止新任务、取消可取消工作、等待有限时间、持久化 Outbox，再终止子进程。
- 强制终止后按 operation ID 对账；未知工具副作用不得自动重放。
- 每次 Core 启动产生新的 process_generation，迟到响应必须匹配 generation。

## 6. 日志与可观测性

结构化日志记录时间、process_generation、request_id、correlation_id、component、severity、error_code。禁止记录 API Key、原始截图、录音、私密对话和完整提示词。诊断包必须由用户预览确认。

## 7. Spike 退出条件

在 macOS 目标版本上完成冷启动、并发请求、流式输出、Core/DSH 强制退出、睡眠唤醒、端口/socket 冲突、凭据轮换、日志脱敏和关闭恢复测试；结果附环境、版本、脚本和原始证据，并更新 ADR-0001/0002/0015/0021。

## 8. 首批内部命令注册

内部命令不等同于公共 REST API。名称和 payload schema 由 [command-registry.json](../protocols/command-registry.json) 与 [command-payloads.schema.json](../protocols/command-payloads.schema.json) 管理。

| Command | 调用方 → 执行方 | 关键约束 |
|---|---|---|
| dialogue.turn.cancel | UI/API → Conversation Core | 仅取消生成和可取消工作；已完成外部副作用不回滚 |
| perception.observation.start | Host → Perception | 必须携带当前 permission_version 和获准观察类型 |
| perception.observation.stop | Permission/Core → Perception | 停止采集，丢弃旧 permission_version 的迟到结果 |
| asset.package.install | UI → Asset Manager | 只接受暂存资源引用；重新校验 hash、manifest、许可和内容策略 |
| asset.package.disable | UI/Policy → Asset Manager | 禁用资源，不删除角色身份和历史 |
| asset.package.uninstall | UI → Asset Manager | 检查引用与依赖后卸载；不得留下悬空资源引用 |
| consent.grant.request | UI → Consent Core | 资格、渠道、参与者、purpose 和 scope 全部通过后才可提交；授权必须有期限/版本 |
| consent.grant.revoke | UI/Policy → Consent Core | 立即撤销并使队列、生成和投递任务失效 |
| content.eligibility.evaluate | Asset Manager/Dialogue Policy → Distribution Policy | 每次按 channel/policy version 评估；不传递身份文件或年龄证明 |

所有命令必须使用统一 RPC Envelope，返回 operation_id 和 accepted/running/completed/failed/unknown 状态。高副作用命令必须有 Idempotency-Key。权限在受理和实际执行前分别检查。命令 accepted 不代表资源安装、观察启动或对话取消已经完成。


| consent.grant.request | UI → Consent Core | 资格、渠道、参与者、purpose 和 scope 全部通过后才可提交；授权必须有期限/版本 |
| consent.grant.revoke | UI/Policy → Consent Core | 立即撤销并使队列、生成和投递任务失效 |
| content.eligibility.evaluate | Asset Manager/Dialogue Policy → Distribution Policy | 每次按当前 channel/policy version 评估；不传递身份文件或年龄证明 |

## 9. 感知与资源安全边界

- Perception Provider 只采集 permission grant 明确覆盖的数据类型；屏幕内容仅在用户授权后处理。
- 环境观察的原始数据不得作为通用 IPC event payload 广播；优先提交最小化摘要和受控资源引用。
- 权限撤回时，停止 provider、取消队列、递增权限版本，旧结果不得写入记忆或进入 DSH 上下文。
- Asset Manager 对导入包做路径、大小、哈希、格式、许可和内容标签校验；资源激活必须等待渲染器首帧/兼容性回执。
- 安装、禁用和卸载操作都必须可查询；Unknown 状态先对账，不自动重复产生外部副作用。
