# 故障排查

| 症状 | 首要检查 | 不应做的事 |
|---|---|---|
| iPhone 找不到 Mac | 两端网络、Mac API listener、Pairing 状态 | 不要关闭防火墙或开放公网端口作为默认建议 |
| Mac 离线 | Core 进程、睡眠状态、局域网 | 不要把草稿标记为已同步 |
| 角色状态不更新 | cursor、权限、Core health、版本冲突 | 不要清空数据库来“修复” |
| DSH 无法聊天 | DSH health、模型凭据、插件状态 | 不要自动切换未经授权的模型 |
| Live2D 不显示 | 资源 manifest、许可、文件摘要、渲染器 | 不要从未知网站下载模型覆盖 |
| 感知不可用 | OS 权限、Provider capability | 不要绕过系统权限 |
| 同步重复消息 | request_id、Idempotency-Key、cursor | 不要删除事件表 |
| 备份无法恢复 | schema、tombstone、资源哈希 | 不要覆盖唯一原始数据库 |

诊断时先收集脱敏日志和版本信息，用户确认后再导出内容型诊断。
