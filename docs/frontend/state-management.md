# Frontend State Management

## 状态分类

- Server State：Core 权威角色、消息、记忆、关系、权限和资源版本。
- View State：当前 Tab、弹窗、展开项、滚动位置、选中角色。
- Turn State：当前回合、stream sequence、tool status、interruption。
- Local Draft State：尚未提交的文字、附件选择和离线草稿。
- Presentation State：Live2D 当前模型 generation、动作、音频进度和播放回执。
- Connectivity State：Host instance、在线状态、last_synced_at、cursor。

## 规则

1. 同一 character_id 的多窗口共享 Server State。
2. 乐观更新必须可回滚，涉及记忆/人格/关系时等待对应 Core 业务提交回执。HTTP 202、事件送达或 Renderer receipt 都不能替代业务提交；清理操作还须分别显示逻辑失效与派生清理进度。
3. cursor 与缓存应用在同一持久化事务中提交。
4. App 重启后恢复草稿和同步状态，不恢复过期的动作/语音播放。
5. 角色切换增加 UI generation，旧角色迟到响应不能写入当前视图。
6. iPhone 未发送草稿与已获准排队的命令分开保存，均不能更新 server_version。pending_local 只说明当前设备暂存，不授予离线写权限；重连不能自动发送未提交草稿。可排队操作见 [OD-026](../implementation/open-decisions.md#od-026)。
7. View State 不导出、不同步；用户偏好按明确的数据模型保存。
