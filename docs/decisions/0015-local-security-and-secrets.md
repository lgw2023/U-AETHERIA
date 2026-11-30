# ADR-0015 本地安全、进程认证与密钥管理

**状态：提议。** 依赖 ADR-0001、0002、0011、0012。

## 决策问题

候选架构包含 Electron、Python Core、感知服务和陪伴专用 DSH；最终技术栈仍见 [OD-014](../implementation/open-decisions.md#od-014)。这些组件可能接触角色资料、模型凭据、屏幕内容和外部工具。仅靠本机地址或 Prompt 无法证明调用者身份，也不能替代运行时权限检查。

## 提议的安全边界

Electron 专有控制仅适用于该候选实现；本机 IPC transport/sender identity 见 [OD-024](../implementation/open-decisions.md#od-024)。无论最终技术栈如何，最小权限、进程身份和 Core 权威边界不变。

| 边界 | 必须执行的控制 |
|---|---|
| Renderer → Electron Main | contextIsolation、sandbox、禁用 nodeIntegration；preload 暴露窄接口；IPC 校验窗口、参数和来源 |
| Electron Main → Core | 传输候选见 OD-024；每次启动生成高熵临时凭据；握手绑定协议版本与进程代次，拒绝重放；凭据不进入 Renderer |
| DSH Plugin → Core | 配对实例 ID、短期凭据、明确 capability、角色与数据 scope；默认只读 |
| Core → DSH | 陪伴专用 DSH_HOME/profile；最小工具集；保留 DSH 审批策略；不复用工作 profile 凭据和历史 |
| Perception → Core | 采集前检查 OS 与应用授权；事件带授权版本、采集时间、来源、有效期；撤权后拒绝迟到结果 |
| Core → 外部模型/服务 | 按用途和接收方授权；发送前构建数据清单；密钥由系统凭据库管理 |
| 本地数据目录 | 目录权限、敏感数据加密；含私密资料的可迁移/外部存储备份须加密，格式与恢复机制待定、日志脱敏；不宣称可抵御同一用户完全权限的恶意软件 |

## D6 首轮候选

私有父子管道配合独立继承的启动凭据。Core 将 capability 绑定到启动身份，拒绝旧代次和重复序列。真实 DSH 双 profile 验证使用单独的 HOME、DSH_HOME、工作目录和合成凭据。签名包、Keychain、同一系统账号的文件和进程边界须按生产威胁模型补测。[Spike A 验证报告](../spikes/spike-a-results.md)

D6 第二轮的 Core→DSH 实验桥接使用启动时继承的私有 socketpair，限定一个会话，取消请求须匹配当前运行身份。生产进程凭据、协议限额和负载门禁仍由 OD-024 评审。[第二轮报告](../spikes/spike-a-round-2.md)

M0 的 CLI socket 仅服务本机用户，Host→Core 私有管道随进程代次更新。定长上限、超时和可丢弃的流式尾部约束本轮 IPC。生产进程身份继续由 OD-024 评审。[M0 初验](../implementation/m0-runtime.md)

## 认证与授权

认证回答“哪个进程/安装实例在调用”；授权回答“它可以对哪些角色、数据和动作做什么”。两者不能合并为一个布尔开关。

调用应携带 installation_id、principal_id、credential_id、capability、目标 owner_id/character_id、用途、scope、有效期、request_id、correlation_id；必要时携带用户授权版本。Core 在入口认证，并在读取、上下文组装、写入、导出、投递和外部调用前检查授权。

DSH 插件能力按最小权限拆分，例如 memory.read.summary、memory.read.selected、memory.candidate.write、avatar.request。默认不提供任意 SQL、文件系统或跨角色读取接口。模型输出不能授予权限。

## 密钥与敏感数据

- Windows 使用 Credential Manager/DPAPI；macOS 使用 Keychain。具体库和恢复行为经原型验证后选定。
- API Key 不写入角色卡、Markdown、事件 payload、普通设置文件或诊断日志。
- 备份默认不含可直接使用的凭据；跨设备恢复时重新授权。
- 截图、原声、声纹、私密经历和模型请求载荷采用独立留存策略，默认不进入通用日志。
- 本地加密密钥与数据备份分开管理；密钥不可恢复时明确告知数据不可解密。
- 诊断包采用脱敏字段和用户预览；不得自动上传聊天原文、截图或密钥。

## 威胁模型范围

首版考虑恶意插件、Renderer 注入、伪造本机请求、日志泄露、跨角色越权、撤权后的迟到请求、工作 DSH 误连接、旧备份复活删除资料、资源包路径穿越，以及提示注入诱发越权工具调用。

首版不承诺抵御已控制用户 OS 账户的恶意软件、内核级攻击、用户主动安装并授予完全权限的恶意程序或外部服务商自身的数据处理行为。

## 验证与重审

未配对进程、过期凭据、错误安装代次和重放 nonce 必须失败；Renderer 无法直接访问 Node、文件系统或密钥；低权限插件不能读取其他角色或私密记忆；撤权后在途请求不得产生新写入/投递；诊断包中合成密钥和隐私标记泄露数为零。两平台分别记录凭据库和权限撤回结果。


## 实施规格映射

- [配对威胁模型](../security/device-pairing.md)
- [API 数据契约](../api/data-contracts.md)
- [权限与撤权流程](../ui-ux/user-flows/permissions.md)

## macOS 固定应用的文字凭据

AVA-A17 的本机 ad-hoc 构建使用 Security.framework 的 SecItem generic password 和系统默认的文件钥匙串 ACL。正常包与验收包采用独立服务名。Bootstrap 按 Owner、规范化资料域、实际 Messages 地址、provider 和引用派生 account，按选定项查询。启动和显式管理触发读取，空闲状态沿用 Core 的健康回读。更新签名或移动应用时的访问行为及恢复步骤见[本机安装说明](../operations/macos-installation.md)。

Bootstrap 通过安全输入框修改该项，把 key 通过私有父子管道交给 launcher，用于创建自有 Host。Core 在路由审批、DSH 初始化和准入时核对目标，DSH transport 在发送前核对接收方、Owner、资料域、引用和鉴权头。Renderer 只接收非秘密投影。CLI 保留环境引用。所选钥匙串项缺失或拒绝访问时，新的自有执行链报告缺项。

A14 的服务授权和计数继续归 Core 管理。Bootstrap 在断开当前代次的自有链、取得 Host 排他锁后修改凭据。钥匙串内保存值和非秘密操作代次，资料目录与本机 UI 目录保存选定目标、草稿关联和操作代次。中断后按当前项核对，实际秘密值仅由用户再次输入。参考 [TN3137](https://developer.apple.com/documentation/technotes/tn3137-on-mac-keychains) 和 [TN3127](https://developer.apple.com/documentation/technotes/tn3127-inside-code-signing-requirements)。
