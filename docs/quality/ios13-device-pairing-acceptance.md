# IOS-13 Mac–iPhone 可信配对与设备撤销 · 实施契约候选

**状态：Design candidate；不是已批准的密码协议或已实现产品契约。**  
基线 main：`6cfaacfd515c97dcb4b18653bc3d0b3cb63fd9ff`，tree `c847d2e8fe7af5252959484ac7f8848371ac2dbb`，Store.VERSION=21。关联 Issue #236、ADR-0023、ADR-0015、OD-024、OD-028、OD-029、DEV-001、Spike C。

## 1. 交付边界

IOS-13 只交付从“未配对”到“可信设备连接”以及设备/安装/会话撤销。Mac Host/Core 是唯一权威；iPhone 是已认证但非权威客户端。用户在 Mac 明确批准之前，iPhone 不能读取 Owner/Character/Device 目录或取得业务 session。

IOS-13 可验证的最小业务能力为：读取本次 pairing 的状态、Host 身份摘要和获准 capability 摘要；不读取聊天、角色、记忆、人格、资产或历史数据，不提交业务命令。该限制可避免把配对冒充 IOS-14 同步。

IOS-14 才实现 Snapshot、增量 Event、cursor、缓存、离线草稿/获准命令、冲突处理、删除/撤权水位和同步恢复。OD-026/029 保持 Open，除非各自完整验收。

不包含公网暴露、蜂窝直连、云 Core、Relay、官方 VPN 支持、多用户协作或多 Host 同步。首轮只验证单 Mac Host 与一个 iPhone 安装的配对路径；不据此冻结未来多设备数量限制。

## 2. 身份与信任对象

| 对象 | 含义 | 不可混同 |
|---|---|---|
| Owner | Mac 本地资料所有者 | 不等于 Device 或 Installation |
| Device | 物理设备身份 | 不因 app 重装而自动等于同一安装 |
| Installation | 一次 app 安装实例 | 重装生成新的 installation_id |
| Host installation | 运行权威 Core 的 Mac 安装 | 不等于每次 Core 启动的 process_generation |
| server_instance_id | 权威数据/Host 恢复世代 | 不等于网络地址、PID 或每次进程代次 |
| Pairing | Owner 授权某 iPhone installation 连接指定 Host 的关系 | 不等于角色、记忆或模型用途授权 |
| Session | Pairing 下的短期认证会话 | 不等于长期设备私钥或 Pairing 本身 |

Pairing/Session 每次业务请求都必须由 Host/Core 当前权威状态校验。客户端自报的 owner_id、character_id、device_id、capability 或 display name 均不是认证证据。

## 3. 目标用户流程

1. Mac Device Center 在本机已认证管理通道中创建短期、单次 challenge，并显示 Host 名称、Host 身份摘要、到期时间和待授权能力。
2. iPhone 通过 Bonjour/mDNS 发现候选 Host。发现结果只提供候选地址；iPhone 必须独立验证 Host 身份，不得因服务名或局域网可达就信任。
3. 用户扫描 QR 或输入短码。challenge secret 只用于引导一次握手，不能承载长期 access/refresh credential，也不得放入 URL/deep link。
4. iPhone 提交安装身份和经批准协议定义的设备密钥证明。Host 仅创建 pending pairing request，不开放业务数据。
5. Mac Device Center 显示设备名称、平台、安装摘要、请求时间和拟授予 capability；Owner 明确批准或拒绝。审批前后都必须验证 challenge 仍有效且绑定原 Host installation。
6. 批准后才创建 active Pairing、签发短期 Session 凭据并安全交付给 iPhone。凭据存储在经 Spike 选定的 OS credential store。
7. iPhone 展示 Paired/Connected 状态。仅允许读取 pairing/session 自身最小状态；本期不拉取角色目录、聊天、缓存或事件。
8. 用户在 Mac 撤销某设备/安装/Pairing 后，Host 事务立即使其所有关联 Session/refresh credential 失效。客户端下一次连接先处理撤销/凭据清理，再允许继续配对。

拒绝、过期、重放或协议不兼容均不得创建可用 Pairing 或签发业务凭据。

## 4. 安全 Spike C：先行决策门禁

以下事项必须由本机 Mac 受控合成 Spike 形成可复核证据；本文件不代替密码学设计。

- TLS 主机身份：证书/公钥生成、信任引导、pinning 范围、证书轮换、Host 重装/恢复后的身份迁移和安全重新配对。
- 设备证明：平台支持的设备密钥生成与签名证明；是否使用 Secure Enclave、Keychain accessibility、备份/迁移策略。
- 密钥协商与传输：采用经平台支持、经安全评审的标准协议/库；禁止自制密码算法或自行拼接未经审阅的密码构件。
- challenge：随机性、有效期、单次使用、Host installation 绑定、能力绑定、nonce/replay 保护、速率限制和失败退避。
- session：短期 access credential、refresh rotation、refresh reuse detection、过期、撤销、并发刷新和时钟偏差。
- 设备生命周期：iPhone app 重装、设备更换/丢失、Mac app 重装、Host database restore、私钥缺失/不可读、证书变化。
- pre-auth 入口：challenge redeem/status 如何仅访问必要的 bootstrap 数据；未经 Mac 批准不得枚举角色、设备目录或敏感状态。
- 可观测性：日志、crash、URL、deep link、剪贴板、诊断包和 SQLite 中不出现密钥、token 或 challenge secret。

Spike 交回协议选择、信任引导图、密钥生命周期、攻击面、负向测试、平台 API 版本、失败恢复和剩余风险。若安全 Spike 未通过，停留在本地模拟界面，不开放生产 LAN pairing。

## 5. 状态机候选

以下状态名用于产品和测试讨论；最终转移与持久字段需由安全 Spike 和 Core 事务设计冻结。

- Challenge：issued → redeemed → pending_approval → approved/consumed；另有 rejected、expired、cancelled。
- Pairing：pending → active → revoked/expired。
- Session：active → rotated/expired/revoked。

关键约束：

- 同一 challenge 只能兑换一次；相同幂等请求只返回原 pending/结果，不重复创建设备或 Pairing。
- challenge 绑定 Host installation、过期时间、请求能力和单次 nonce；Host 身份或能力变化使 challenge 失效。
- Mac approve/reject 是唯一建立 Pairing 的用户确认；redeem 不能自动批准。
- Pairing revoke 与 Session revoke 在 Host 权威事务中原子推进修订；后续请求和 refresh fail-closed。
- 并发 approve/revoke、refresh/revoke 和过期/重放必须确定性对账；未知结果查询原 request，不更换 key 盲目重发。
- 设备/安装撤销不删除 Character、Memory 或历史。重新配对创建新的有效安装/会话授权，不恢复旧 credential。

## 6. 当前 API 草案缺口

当前 OpenAPI 有 createPairingChallenge、redeemPairingChallenge、listDevices、getDevicePairing 和 revokeDevicePairing 的提案，但不能据此认为生产 API 已实现。

必须先明确：

1. create challenge 是 Mac 本机管理操作，不应成为任意未认证 LAN caller 可调用的通用公开 endpoint。
2. redeem 是受限 pre-auth bootstrap；需定义 Host identity proof、installation/device proof、challenge-bound status 查询和拒绝路径。
3. 缺少明确 Host approval/deny 的 command/receipt 及 UI 身份确认。
4. 缺少 approved 后 session credential 的一次性签发/交付、refresh、rotation、reuse detection 和 revoke 结果。
5. GET /devices 与 GET pairing 的 principal 需要区分 Mac 本地 Owner 管理 principal 与 paired iPhone principal；不能统一用一个 paired-device bearer 假设解决配对前管理。
6. OpenAPI pairing_code 被写成 response 中 writeOnly，语义不正确；挑战秘密只能通过受控 Mac UI 显示一次，不写 URL/日志。
7. Device/Installation/Pairing/Session 的外键、唯一约束、revocation version、Host installation 和 server_instance_id 需要规范化。
8. device-sync-schema-draft.sql 仍是草案；当前生产 Store.VERSION=21，001–021 迁移中没有设备配对表。不得直接套用草案或抢先编号 migration。

## 7. 授权与数据边界

Pairing 仅证明 installation 已获准连接 Host。每个后续业务请求仍需验证 Owner/Character scope、operation capability、purpose/recipient、permission_version、consent（适用时）、数据资格、资源有效期、Pairing/Session 状态和角色/会话生命周期。

配对不得自动开启屏幕观察、麦克风、长期记忆、人格反思、A27 continuous_memory、主动通知或外部 Provider 发送。不得默认下发全部聊天、原始截图、录音、私密记忆或附件。

Host revoke 在服务端立即拒绝后续请求；离线设备无法即时收到撤销。本期不持有业务缓存，因此本机凭据清理在下次连接先执行。IOS-14 必须另外决定缓存加密、cache key 销毁、离线撤销窗口和旧数据隔离。

## 8. 验收矩阵（设计要求，不代表已通过）

| ID | 场景 | 预期 |
|---|---|---|
| PAIR-01 | 未配对设备访问设备/角色目录 | fail-closed，不泄露存在性 |
| PAIR-02 | 过期、已消费或被取消 challenge | 不兑换、不签发 session |
| PAIR-03 | challenge 重放/不同 payload 同 key | 原结果或冲突；不重复创建 |
| PAIR-04 | 猜码、暴力尝试、并发 redeem | 速率限制、退避、单次消费 |
| PAIR-05 | 伪造 Bonjour/错误 Host 证书 | 拒绝连接，不展示信任成功 |
| PAIR-06 | QR 被拍摄/短码泄露 | 仍需设备证明和 Mac 显式批准 |
| PAIR-07 | Mac 拒绝 pending request | 无 Pairing、无业务 Session |
| PAIR-08 | approve 与 revoke 并发 | 唯一线性化结局，旧 Session 不存活 |
| PAIR-09 | access 过期/refresh 轮换/旧 refresh 重放 | 原键对账，旧 refresh 不能再发新 session |
| PAIR-10 | Pairing revoke 后旧 access/refresh 请求 | Host 立即拒绝 |
| PAIR-11 | iPhone app 重装/installation_id 改变 | 旧安装撤销，新安装重新配对 |
| PAIR-12 | Mac Host 重装/数据库恢复/server_instance_id 改变 | 按批准的身份恢复策略重新验证或重新配对 |
| PAIR-13 | Wi-Fi/IP 变化、睡眠唤醒 | 重新发现并验证 Host 身份，不盲信新地址 |
| PAIR-14 | 跨 Owner/Character/Pairing 访问 | 无枚举、无越权 |
| PAIR-15 | 日志/URL/deep link/诊断/SQLite secret scan | 无 challenge secret、private key、access/refresh token |
| PAIR-16 | Keychain 缺失/拒绝访问/设备离线撤销后重连 | 安全阻断并提供明确恢复路径 |

正式执行需记录实际 Host/设备、macOS/iOS、网络、协议/库版本、Keychain 行为、请求 trace、SQLite 逐时快照、失败样本和清理结果。真实用户数据和真实 Provider 不进入 fixture。

## 9. 与其他工作包的关系

- IOS-12 已在 schema21 正式合并；保留其人格/审核/历史 outcome。
- AVA-A27 已合并；Pairing 不修改其本机调度、连续认知和用途规则。
- AVA-A28 当前独立 Draft；IOS-13 不改其 Memory retrieval。
- IOS-14 承担 Snapshot/Event/cursor/cache/offline command/conflict。配对通过不能替代 IOS-14 同步验收。

## 10. 相关资料

- ADR-0023：Mac Host 配对、设备身份与本地同步。
- ADR-0015：本地安全、进程认证与密钥管理。
- OD-024：本机 IPC 传输与进程安全边界。
- OD-028：配对身份、密钥与凭据生命周期。
- OD-029：本地资料、iPhone 缓存与密钥销毁。
- docs/security/device-pairing.md：设备配对威胁模型。
- docs/database/mac-iphone-sync-protocol.md：后续 IOS-14 同步提案。
- docs/quality/database-sync-acceptance-matrix.md：Planned 数据与同步测试矩阵。
