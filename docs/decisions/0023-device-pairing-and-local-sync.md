# ADR-0023 Mac 主机配对、设备身份与本地同步

**状态：Mac-host 产品模式已确认；配对和同步协议提议。** 确认日期：2026-11-20。依赖 ADR-0008、0011、0014、0015、0020、0021、0022。

## 决策

首版 Mac 是权威主机，iPhone 通过显式配对访问 Mac Core。设备身份与用户/角色身份分离。首版同步范围仅为 Mac 与已配对 iPhone 的本地连接、缓存刷新和离线草稿提交；不提供云同步。

## 身份实体

- Owner：本地资料所有者。
- Character：稳定角色身份。
- Device：物理/逻辑设备身份，例如一台 Mac 或一台 iPhone。
- Installation：某次应用安装实例；重装可产生新的 installation_id。
- Pairing：Owner 授权某个 Device/Installation 连接指定 Mac Host 的关系。
- Session：一次连接会话，具有短期凭据、创建时间、过期时间和撤销状态。

撤销 Pairing 后，旧凭据立即失效。重装、设备遗失或凭据泄露可单独撤销 Installation/Device，不需要删除角色。

## 配对流程（提议）

1. 用户在 Mac Companion 设置中选择“添加 iPhone”，生成短期、单次使用的配对挑战。
2. iPhone 扫描二维码或输入一次性配对码；码仅用于引导握手，不承载长期访问 Token。
3. 双端确认设备名称、主机名称和拟授予的能力。
4. 建立加密通道并交换公钥/设备标识；Mac 用户确认后创建 Pairing 记录。
5. 服务端签发短期访问 Token 和可轮换的刷新凭据；密钥存入 macOS Keychain/iOS Keychain。
6. iPhone 获取角色列表和获准数据范围；不默认复制全部聊天、截图或私密附件。

Bonjour/mDNS 可用于局域网发现，但不得作为认证机制。服务发现、TLS 证书固定、密钥派生、配对码熵和刷新 Token 轮换必须由安全 Spike 确定。

## 同步语义

Mac 是首版唯一权威写入者。iPhone 发送的是命令/草稿，不直接写 Mac 数据库。服务端成功提交后，事件进入 Outbox，客户端按 cursor 拉取或通过 WebSocket 收到通知。

- 服务端事件有单调序号或可分页 cursor；cursor 与事件 ID 分开。
- 客户端本地保存 last_applied_cursor，事务内更新本地缓存和游标。
- 重复事件按 event_id 幂等应用。
- 同一客户端命令使用原 request_id/idempotency_key 重试。
- 离线草稿有本地 UUID、创建设备、创建时间和依赖版本；重新连接时显示待提交状态，由 Core 重新校验权限与 expected_version。
- 人格、关系、记忆更正、删除和撤权不得使用简单 last-write-wins。
- 删除/遗忘标记优先于旧缓存和旧备份；撤销配对后清除本地受保护缓存的具体范围需向用户说明。
- 设备本地缓存按最小化原则保存；私密记忆、原始截图和录音默认不下发。

## Mac 离线行为

iPhone 可查看最近一次成功同步且允许缓存的角色资料、消息和资源缩略图；可以写草稿、浏览已缓存历史。所有未提交操作显示“仅保存在此 iPhone”。Mac 恢复后逐项提交，冲突时展示差异并要求用户选择或重新编辑。离线时不得调用另一条云模型路径假装 Core 在线。

## 远程访问

首版不将 Mac API 暴露到公网，不承诺蜂窝网络直接访问。用户自建 VPN/Tailscale 等方案可作为社区文档研究方向，但需单独评估认证、路由、可达性和支持边界。官方 Relay/云端 Core 需新 ADR。

## 验收

配对、刷新凭据、撤销、设备重装、Mac 睡眠、Wi-Fi 切换、局域网断开、重复提交、游标回退、缓存清除和角色删除均有测试。Mac 离线时 iPhone 不显示权威写入成功；Mac 恢复后草稿按幂等规则提交。未配对设备不能枚举角色或设备。


## 实施规格映射

- [DEV-001](../product/feature-specifications/DEV-001-device-sync.md)
- [配对用户流程](../ui-ux/user-flows/device-pairing.md)
- [iOS 缓存 Schema](../database/ios-cache-schema.sql)
- [配对威胁模型](../security/device-pairing.md)


## 数据与同步协议深化

Mac/iPhone Snapshot、增量事件、cursor、离线命令、冲突、Host instance 变化和撤销配对的完整提案见 [Mac ↔ iPhone Local Sync Protocol](../database/mac-iphone-sync-protocol.md)。逻辑实体/物理表映射见 [Production Entity-to-Table Mapping](../database/production-entity-table-map.md)。当前配对 SQL 仍是草案，需先完成 canonicalization 和编号 migration。


## IOS-13 / IOS-14 实施切分（2026-12-03，开发范围提案）

为避免将设备信任和数据同步混成一个交付，分为两个独立工作包：

- **IOS-13：可信配对与设备撤销。** Device/Installation/Pairing/Session 身份，Mac 短期 challenge、iPhone 设备证明、Mac 显式批准、Host 身份验证、短期会话凭据、Keychain 生命周期、设备列表与撤销。配对只建立连接信任，不自动授予 Character、Memory、Perception、模型用途或通知权限。
- **IOS-14：本地同步。** Snapshot、watermark、增量 Event、cursor、iPhone 缓存与密钥、离线草稿/获准命令、冲突和撤权/删除水位恢复。未配对前不启动数据同步；配对成功不等于同步完成。

IOS-13 不选择 TLS pinning、密钥协商、Secure Enclave 或 refresh-token 算法。以上仍由 OD-028 和 Spike C 的安全证据决定；未通过安全 Spike 不得开放生产配对。Bonjour/mDNS 仅用于发现。当前 OpenAPI 和 device-sync-schema-draft.sql 仍是提案，不等同于已实现路由或生产迁移。

范围、缺口和验收矩阵见 [IOS-13 Device Pairing Contract](../quality/ios13-device-pairing-acceptance.md) 与 [Issue #236](https://github.com/lgw2023/U-AETHERIA/issues/236)。本段不改变 ADR-0023 的提议状态，也不关闭 OD-026/028/029。
