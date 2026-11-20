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
2. 乐观更新必须可回滚，涉及记忆/人格/关系时优先等待 Core receipt。
3. cursor 与缓存应用在同一持久化事务中提交。
4. App 重启后恢复草稿和同步状态，不恢复过期的动作/语音播放。
5. 角色切换增加 UI generation，旧角色迟到响应不能写入当前视图。
6. iPhone 离线写操作标记 pending_local，不能更新 server_version。
7. View State 不导出、不同步；用户偏好按明确的数据模型保存。
