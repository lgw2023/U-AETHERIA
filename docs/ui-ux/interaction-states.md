# UI 交互状态规范

所有远程/异步页面至少定义以下状态：

| 状态 | 视觉和交互要求 |
|---|---|
| Loading | 显示正在加载的具体对象；避免无期限 spinner |
| Empty | 解释为什么为空并给出可执行入口 |
| Ready | 展示最后更新时间和当前角色/设备 |
| Saving | 防止重复提交，显示操作目标 |
| Saved | 仅在 Core receipt 成功后显示权威保存成功 |
| Pending Local | 明确“仅保存在此 iPhone”，不显示为云端/角色已保存 |
| Offline | 显示 Mac 离线和 last_synced_at |
| Conflict | 展示双方版本/差异，提供重试或手动解决 |
| Permission Denied | 说明哪项能力受影响，不阻断无关能力 |
| Failed | 给出可恢复操作和 request_id（高级诊断可见） |
| Unsupported | 说明当前平台不支持，不伪装为临时故障 |
| Revoked | 清理受保护缓存并提示重新配对/授权 |

聊天状态：sending、accepted、streaming、tool_running、completed、interrupted、failed、unknown。Unknown 不应被渲染成成功或失败的确定结论。

角色视觉状态：loading、ready、speaking、listening、thinking、resting、degraded；这些状态是表现层投影，不修改角色人格和情绪数据。
