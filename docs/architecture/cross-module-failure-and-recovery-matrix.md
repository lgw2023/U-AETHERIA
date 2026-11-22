# Cross-Module Failure & Recovery Matrix

**状态：Proposed operational/product contract。** 本矩阵描述用户可见降级和恢复行为，不替代各模块故障模型。

| 故障点 | 用户可见状态 | 必须保留 | 禁止行为 | 恢复动作 |
|---|---|---|---|---|
| Companion Core 无法启动 | Host unavailable | 未提交草稿/诊断信息 | 显示虚假的在线或保存成功 | 检查 DB/迁移/进程状态，按 operation 恢复 |
| DSH 未配置 | Setup required | 角色资料、聊天草稿 | 伪造可聊天能力 | 用户配置 Provider 后重新检查能力 |
| DSH 请求超时 | Unknown/Recovering | 原 turn_id、operation_id | 新建相同工具副作用重试 | 查询原 operation/tool_call_id |
| Memory/Index 不可用 | Memory degraded | 已提交消息 | 伪称已记住或伪造召回 | 重建索引/重试候选处理 |
| Perception 权限拒绝 | Perception disabled | 手动聊天能力 | 反复请求或绕过 OS 权限 | 用户从设置重新授权 |
| Perception Provider 故障 | Observation unavailable | 最近有效且未过期状态 | 把 Provider 失败解释为“没有变化” | Provider 恢复后按 expiry 判断是否还可用 |
| Permission 撤回竞态 | Revoked/Cleanup pending | 撤权记录和清理 operation | 接受旧 permission_version 结果 | 丢弃迟到结果，完成清理并核对 receipt |
| Proactive Provider/DSH 失败 | Candidate failed/suppressed | trigger 与决策原因 | 过期后无限补发 | 对账原 candidate，检查 expiry |
| Delivery/APNs 无回执 | Accepted/Unknown | delivery_id | 显示已展示/已读 | 查询渠道回执或标记 unknown |
| Renderer 崩溃 | Avatar degraded | Active Binding、聊天状态 | 影响 Core/文字消息 | 重启 Renderer，从最新 binding 恢复 |
| 模型/衣装加载失败 | Previous outfit retained | 上次成功 binding | 提前提交新衣装 | 重试/静态 fallback |
| Voice/Playback 故障 | Text-only/degraded | 已提交文字 | 伪造播放完成/口型 | 用户显式重试音频 |
| Asset manifest/许可失败 | Rights restricted/invalid | 旧资源与角色身份 | 激活未验证包 | 修正来源/许可/manifest 后重新验证 |
| iPhone 网络断开 | Host offline | 缓存、pending_local 草稿 | 显示 Mac 已保存 | 重连后按原请求 ID 和版本核对 |
| Sync cursor 冲突 | Sync conflict | 本地已应用事务 | 跳过事件或 last-write-wins | Snapshot 重同步或用户解决冲突 |
| Pairing revoked | Revoked/cache cleanup | 撤销状态 | 接受旧凭据访问 | Host 拒绝；客户端可达时清理缓存 |
| Search index 重建中 | Memory search degraded | 权威 Memory/Tombstone | 从旧索引返回已遗忘内容 | 按 tombstone watermark 重建 |
| 多模块事件重复 | Processing/deduplicated | event_id/payload_hash | 重复执行副作用 | Inbox 幂等处理 |
| 事件 payload 冲突 | Protocol conflict | 原始冲突证据 | 覆盖已处理事件 | 拒绝并进入诊断/人工修复 |

## 恢复状态的共同规则

1. 任何副作用状态 Unknown，先查询原 operation，不创建新副作用。
2. 权限、Consent、Policy 或 Character 状态变化优先使旧异步结果失效。
3. UI 区分 accepted、completed、displayed、played、read；没有回执不推断。
4. 恢复时重新验证 owner/character/scope、permission_version、policy_version、expiry 和 generation。
5. Saved/Applied 需要相应权威写入成功；Completed 还需要该 Operation 定义的全部必需阶段完成，不能只由数据库提交推断。
6. Avatar、Voice、Perception 等可选能力失败不阻断手动文字对话；Core/DB、DSH/Provider 或必要授权校验不可用时，保留草稿/历史并显示实际不可用能力，不伪造回复。
