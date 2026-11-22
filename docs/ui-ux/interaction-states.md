# UI 交互状态规范

所有远程/异步页面至少定义以下状态：

| 状态 | 视觉和交互要求 |
|---|---|
| Loading | 显示正在加载的具体对象；避免无期限 spinner |
| Empty | 解释为什么为空并给出可执行入口 |
| Ready | 展示最后更新时间和当前角色/设备 |
| Saving | 防止重复提交，显示操作目标 |
| Accepted / Pending | 已受理、等待处理；HTTP 202 不显示为保存完成 |
| Saved | 仅在对应 Core 业务提交回执成功后显示权威保存成功；投递/播放回执不能代替 |
| Pending Local | 明确“仅保存在此设备”；未发送草稿与获准排队的命令分别标注，不显示为角色权威保存成功 |
| Offline | 显示 Mac 离线和 last_synced_at |
| Conflict | 展示双方版本/差异，提供重试或手动解决 |
| Permission Denied | 说明哪项能力受影响，不阻断无关能力 |
| Failed | 给出可恢复操作和 request_id（高级诊断可见） |
| Unsupported | 说明当前平台不支持，不伪装为临时故障 |
| Revoked | 阻断被撤销 scope/purpose 的后续使用；设备撤销在客户端获知后停止受保护缓存访问并执行清理 |
| Cleanup Pending / Partial Failure | 区分逻辑失效、各消费者清理及尚未确认的离线设备；提供范围与进度 |
| Unknown | 核对原操作状态；不显示确定成功/失败，不用新请求重做副作用 |

聊天状态：sending、accepted、streaming、tool_running、completed、interrupted、failed、unknown。Unknown 不应被渲染成成功或失败的确定结论。

这些是 UI 视图状态，不是一套可以覆盖 Turn、Operation、Delivery、Permission 和 Pairing 的通用后端枚举。业务提交、设备送达、实际 displayed/played 和用户已读/回复分别映射；completed 必须说明完成的是哪个对象。实际字段以 [API/IPC/Event 映射](../architecture/e2e-api-ipc-event-map.md) 为准，尚未建模的清理阶段保持设计缺口，不能声称现有 API 已返回。

离线未发送草稿不会因重连自动发送；只有用户明确提交且契约允许排队的命令才按新权限/版本重新校验。断线不等于撤销，配对成功也不等于取得采集、外发或记忆授权。

角色视觉状态：loading、ready、speaking、listening、thinking、resting、degraded；这些状态是表现层投影，不修改角色人格和情绪数据。
