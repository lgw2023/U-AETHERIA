# Navigation and Window Management

## macOS windows
Pet、Chat、Character Studio、Memory/Growth、Settings 可独立窗口。每个窗口通过 deep link/route 传递 character_id 与可选 conversation_id；窗口关闭不结束 Core 会话。重复打开相同角色聊天应聚焦既有窗口或共享同一 conversation，不创建隐藏重复会话。

## iOS navigation
Tab 为 Companion、Chat、Memories、Settings。深链必须校验当前配对、角色范围和渠道策略；未知/撤销目标显示安全错误。返回导航不丢失未提交草稿。

## Role switching
切换角色时停止旧角色的音频和 Avatar 动作，隔离迟到流式响应，清空角色特定临时视图状态；不删除全局 UI 偏好。
