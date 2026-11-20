# 进程、回合与关闭生命周期

## macOS Host 启动

1. Electron Main 确定数据目录、取得单实例锁并初始化安全 IPC。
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
5. 建立 WebSocket 订阅；断线后先按 cursor 补齐，再发送离线草稿。

## 回合

客户端创建稳定 client_request_id；Core 以 owner、character、conversation、pairing 和 request ID 做幂等。Core 分配 turn_id 和 session_generation。DSH 的 session/request/tool IDs 作为外部执行引用保存，不代替产品 turn ID。

iPhone 收到 accepted 只表示 Core 接受请求，不代表消息已经完成。文字、语音和 Avatar 各自回执。用户切换角色时，旧回合表现投递标记为 superseded；已执行工具按 DSH 状态继续对账。

## Mac 离线时

iPhone 显示离线状态和最后同步时间。只允许浏览本地缓存、编辑草稿和有限本地偏好；所有写操作标记 pending_local。不得本地模拟人格演化、记忆确认或关系结算。Mac 恢复后按幂等键和 expected_version 逐项提交；冲突进入用户可见解决流程。

## 退出

1. 停止接受新回合，保留未提交输入草稿。
2. 取消过期主动候选、音频播放和可安全取消的感知采集。
3. 等待有界时间处理已提交事务和 Outbox；无法确认的外部执行标记 unknown。
4. 关闭 API listener 和配对会话，刷新可安全持久化的游标。
5. 关闭 Renderer，停止 Core 和 Perception 自有子进程。
6. 仅停止由本安装实例启动的陪伴 DSH；不触碰工作 DSH。
7. 写入退出诊断摘要并释放单实例锁。

## 崩溃恢复

- 不补播过期动作和音频。
- 不自动重试结果未知的外部副作用。
- 读取 Outbox、消费者游标和 DSH 回执，对账后恢复。
- Renderer 可重建；Core 数据提交是权威。
- DSH 不可用时允许读取已提交角色历史，但不伪造 Agent 回复。
- Pairing 凭据撤销后，iPhone 不得继续读取缓存以外的主机数据；缓存清理策略按用户可见的撤销流程执行。
