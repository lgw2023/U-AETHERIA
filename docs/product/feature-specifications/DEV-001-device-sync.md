# DEV-001 Mac/iPhone 配对与同步

- Status: Committed
- Priority: P0
- Platforms: macOS / iOS
- ADR: 0021, 0022, 0023

## 目标
iPhone 访问 Mac 上同一角色；Mac 离线时可浏览缓存和保存草稿。

## 权威
Mac Core 唯一权威写入。iPhone 缓存和草稿不等于角色状态更新。

## 配对
Mac 创建短时挑战；iPhone 提交设备证明；Mac 用户确认；创建 Pairing；凭据进入 Keychain。发现协议不是认证。

## 同步
cursor 只在缓存事务提交后前进。草稿以原 request_id/idempotency_key 重试。人格、记忆、关系和授权冲突不能 last-write-wins。

## 验收
未配对设备无法读取；撤销凭据失效；Mac 离线显示 pending_local；重连后重复提交不重复效果；host instance 变化触发快照重同步。
