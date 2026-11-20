# API 交互流程与错误边界

## 创建对话

POST turn → 202 accepted + turn_id → WebSocket subscribe → deltas/tool status → turn.completed → GET turn 确认权威消息。若 POST 超时，使用原 Idempotency-Key 查询/重试；不能新建 key。

## 编辑人格

GET persona/version → 用户编辑 → PATCH with If-Match → 200 new persona_version；409 时拉取新版本并让用户重新应用差异。自动演化候选不可覆盖用户编辑。

## 记忆遗忘

POST forget with Idempotency-Key → 202 operation_id → GET operation → progress stages (source, derived summaries, index, DSH context, device cache) → completed receipt。不得在 accepted 阶段显示“已彻底删除”。

## 配对

Mac 本地用户创建 challenge → iPhone 扫码 → Host 用户确认设备 → 双方验证 host identity → Pairing active → credential rotation。mDNS 只发现，不认证。

## 同步

GET events(cursor) → 客户端事务 apply events + update cursor → ACK cursor。遇到过期 cursor/host instance mismatch → snapshot resync。事件缺口不能被静默跳过。

## 权限撤回

用户撤回 → permission_version++ → stop acquisition → cancel queued work → invalidate pending model sends/deliveries → return receipt。第三方 Provider 已接收的数据按 Provider 保留规则另行处理并向用户说明。
