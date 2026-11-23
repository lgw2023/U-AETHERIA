# 进程、回合与关闭生命周期

## macOS Host 启动

1. macOS Host Shell 确定数据目录、取得单实例锁并初始化安全 IPC（Electron Main 为候选实现）。
2. Main 启动 Companion Core，传递一次性握手信息；Core 校验数据版本并报告健康状态。
3. Main 启动/连接陪伴 DSH runtime，核对 profile、DSH 版本和插件清单。
4. 启动 REST/WebSocket listener 和 Pairing Service；只开放受配对授权的接口。
5. Renderer 加载，取得不含秘密的启动快照；只有 Core 可写且角色状态恢复后才允许提交新回合。
6. Perception 按用户授权逐项启动；单个 Provider 不可用不阻塞聊天。

## iPhone 连接

1. App 前台时检查本地网络权限和 Mac Host 可达性。
2. 通过已配对凭据完成认证；服务端校验 Pairing、Installation、授权版本和能力。
3. 客户端读取服务端兼容元数据和当前 cursor。
4. 在本地事务中应用缓存事件并推进 cursor。
5. 建立 WebSocket 订阅；断线后先按 cursor 补齐，再处理用户已明确提交且获准离线排队的命令；未发送草稿不自动发送。

## 回合

客户端为同一次逻辑操作创建稳定 request_id 和 Idempotency-Key，重试沿用；不是按文本内容去重。Core 按已认证 owner/principal、operation scope 与 key 摘要查幂等账本，character/conversation 的 scope 归属由 [Operation 矩阵](../api/operation-idempotency-pagination-matrix.md) 定义，不能在此另定一种拼接键。Core 分配 turn_id 和 session_generation；DSH 的 session/request/tool IDs 作为外部执行引用保存，不代替产品 turn ID。

iPhone 收到 accepted 只表示 Core 接受请求，不代表消息已经完成。文字、语音和 Avatar 各自回执。用户切换角色时，旧回合表现投递标记为 superseded；已执行工具按 DSH 状态继续对账。

## Mac 离线时

iPhone 显示离线状态和最后同步时间。只允许浏览获准缓存、编辑草稿和明确属于设备本地的有限偏好；拟改变 Mac 权威状态的输入标记 pending_local。设备本地偏好保存不等于等待 Mac 提交；草稿也不自动成为可重放业务命令。Mac 恢复后仅处理用户已明确提交且获准离线排队的操作，重新校验原幂等身份、权限与适用版本；未发送草稿保留在本地。冲突进入用户可见流程。不得本地模拟人格演化、记忆确认或关系结算。

## 退出

1. 停止接受新回合，保留未提交输入草稿。
2. 取消过期主动候选、音频播放和可安全取消的感知采集。
3. 等待有界时间处理已提交事务和 Outbox；无法确认的外部执行标记 unknown。
4. 关闭 API listener 和配对会话，刷新可安全持久化的游标。
5. 关闭 Renderer，停止 Core 和 Perception 自有子进程。
6. 仅停止由本安装实例启动的陪伴 DSH；不触碰工作 DSH。
7. 写入退出诊断摘要并释放单实例锁。

M0.1 重启顺序为旧 DSH 日志只读对账、Core 构建近期完整回合快照、新 Session 接收快照后派发等待队列。旧运行实例与队列生命周期独立。[M0.1 恢复合同](../implementation/m01-conversation-history.md)

## 崩溃恢复

- 不补播过期动作和音频。
- 不自动重试结果未知的外部副作用。
- 读取 Outbox、消费者游标和 DSH 回执，对账后恢复。
- Renderer 可重建；Core 数据提交是权威。
- DSH 不可用时允许读取已提交角色历史，但不伪造 Agent 回复。
- Pairing 凭据撤销后，iPhone 不得继续读取缓存以外的主机数据；缓存清理策略按用户可见的撤销流程执行。
