# 进程、回合与关闭生命周期

## 启动

1. Electron Main 确定数据目录、取得单实例锁并初始化安全 IPC。
2. Main 启动 Companion Core，传递一次性握手信息；Core 校验数据版本并报告健康状态。
3. Main 启动/连接陪伴 DSH runtime，核对 profile、DSH 版本和插件清单。
4. Renderer 加载，取得不含秘密的启动快照；只有 Core 可写且角色状态恢复后才允许提交新回合。
5. Perception 按用户授权逐项启动；单个 Provider 不可用不阻塞聊天。

## 回合

client_request_id 在客户端创建；Core 以 owner、character、conversation 和 request ID 做幂等。Core 分配 turn_id 和 session_generation。DSH 的 session/request/tool IDs 作为外部执行引用保存，不代替产品 turn ID。

用户切换角色时，旧回合的表现投递标记为 superseded；已执行工具按 DSH 状态继续对账。切换会话代次后，迟到文字、语音和动作不能写入新角色。

## 退出

1. 停止接受新回合，保留未提交输入草稿。
2. 取消过期主动候选、音频播放和可安全取消的感知采集。
3. 等待有界时间处理已提交事务和 Outbox；无法确认的外部执行标记 unknown。
4. 关闭 Renderer，停止 Core 和 Perception 自有子进程。
5. 仅停止由本安装实例启动的陪伴 DSH；不触碰工作 DSH。
6. 写入退出诊断摘要并释放单实例锁。

## 崩溃恢复

- 不补播过期动作和音频。
- 不自动重试结果未知的外部副作用。
- 读取 Outbox、消费者游标和 DSH 回执，对账后恢复。
- Renderer 可重建；Core 数据提交是权威。
- DSH 不可用时允许读取已提交角色历史，但不伪造 Agent 回复。
