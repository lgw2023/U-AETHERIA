# 验收矩阵

本矩阵定义可复现验收场景。每条测试应在执行报告中记录平台、OS、应用/Core/DSH 版本、输入、预期、实际结果和证据位置。

| ID | 场景 | 预期 | 证据 |
|---|---|---|---|
| ID-01 | 改名、换衣装、换模型 | character_id 不变 | DB 记录与 UI 回执 |
| ID-02 | 创建同名角色 | 记忆和关系隔离 | 召回测试 |
| ID-03 | 复制角色 | 私人经历、权限和关系不复制 | 导出清单 |
| DSH-01 | 陪伴 DSH 与工作 DSH 同时运行 | 进程、配置、凭据和插件隔离 | 进程树/目录快照 |
| DSH-02 | 插件审批后重启 | 区分已批准、已保存、已加载、可调用 | 插件清单 |
| EVT-01 | 同 event_id 同 payload 重发 | 只处理一次 | Outbox/consumer 表 |
| EVT-02 | 同 event_id 不同 payload | 拒绝并记录冲突 | 错误事件 |
| EVT-03 | 提交后发布前崩溃 | 恢复后发布一次 | 故障注入日志 |
| MEM-01 | 多轮后召回事实 | 召回正确主体和证据 | 评测集 |
| MEM-02 | 用户纠正事实 | 旧事实不再作为有效认知 | 版本差异 |
| MEM-03 | 遗忘后重建索引 | 不重新召回被忘记内容 | 检索回归 |
| REL-01 | 同来源关系事件重放 | 不重复结算 | 关系事件表 |
| AV-01 | 换装加载中再次换装 | 只确认最后成功代次 | Renderer trace |
| AV-02 | 不支持动作 | 返回 unsupported，文字照常送达 | 播放回执 |
| AV-03 | 隐藏/睡眠恢复 | 资源恢复且无高频空转 | CPU/GPU 记录 |
| AUD-01 | 用户打断语音 | 旧音频停止，文字状态保留 | 时间戳与音频回执 |
| PRC-01 | 撤回截图权限后迟到图像返回 | 丢弃且不写入记忆 | 权限版本检查 |
| PRC-02 | 单次窗口切换 | 不推断用户情绪或困难 | 模型请求数为零 |
| PRO-01 | 同一任务完成事件重发 | 最多一条主动提示 | delivery 表 |
| PRO-02 | 用户正在通话 | 不主动语音 | 投递回执 |
| SCH-01 | 睡眠后错过提醒 | 按有效期决定过期/延后，不补发全部 | Scheduler trace |
| SEC-01 | 未配对进程调用 Core | 拒绝 | 安全日志 |
| SEC-02 | 插件读取其他角色 | 拒绝 | 权限测试 |
| MIG-01 | 重复导入快照 | 新增零重复记录 | 导入报告 |
| MIG-02 | 通用数据迁移导入到 macOS | 仅迁移明确支持的通用数据；不代表 Windows 是正式运行平台；OS 权限必须重新授予 | 迁移报告 |
| REL-02 | 旧备份恢复已删除角色 | tombstone 阻止复活 | 删除水位 |
| PKG-01 | 资源包路径穿越/哈希错误 | 安装失败 | 资源校验日志 |
| PKG-02 | 无授权 YUI 资源进入公开包 | CI 阻断 | 资产扫描 |
| OPS-01 | Core/Renderer/DSH 任一崩溃 | 其余组件按定义降级并可恢复 | 故障注入报告 |
| UI-01 | 首次启动跳过可选权限 | 可创建角色并进入基本界面，未授权能力标记 unavailable | E2E + permission state |
| UI-02 | Mac 离线时 iPhone 编辑草稿 | 明确 pending_local，不显示权威保存成功 | iOS E2E |
| UI-03 | 多窗口打开同一角色 | 共享 character/conversation 状态，无重复回合 | macOS E2E |
| API-01 | 同 Idempotency-Key 同 payload 重试 | 返回同一 operation/turn，不重复副作用 | API contract |
| API-02 | 同 Idempotency-Key 不同 payload | 返回 idempotency_conflict | API contract |
| API-03 | expected_version 过期 | 返回 409，UI 展示冲突，不覆盖 | API + E2E |
| API-04 | 未知枚举值/新可选字段 | 旧客户端安全降级 | Swift/TypeScript fixtures |
| GROW-01 | 用户编辑与自动人格候选并发 | 用户编辑优先，旧候选重新评估 | Domain integration |
| GROW-02 | 人格回滚 | 创建新版本，不删除历史，不复活遗忘事实 | DB + E2E |
| GROW-03 | 情绪衰减 | 时间推进更新动态状态，不写成长久人格事实 | Fake clock unit |
| DEV-01 | Host instance ID 改变 | iPhone 触发快照重同步，不沿用旧 cursor | Sync integration |
| DEV-02 | 撤销配对时客户端离线 | Host 立即拒绝后续请求；客户端下次连接清理缓存 | Security E2E |
| PRIV-01 | 模型 Provider 切换 | 重新确认接收方和数据用途授权 | Privacy integration |
| PRIV-02 | 诊断导出 | 预览内容并经用户确认，不默认上传 | UI + privacy test |
| TEST-01 | Mock DSH 未配置真实密钥 | 可完成所有核心契约测试 | CI |

## 功能追踪

每条验收用例应关联 Feature ID、ADR、API operation/event、数据库实体、测试层级和报告链接。尚未实现的用例状态为 Planned，不得标记 Passed。
