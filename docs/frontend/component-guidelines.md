# UI Component Guidelines

## 组件分类
- Foundation：Button、TextField、Toggle、Dialog、List、Navigation。
- Companion：CharacterHeader、AvatarStage、EmotionIndicator、PresenceStatus。
- Dialogue：MessageBubble、Composer、AttachmentPreview、StreamingText、ToolProgress、PlaybackControl。
- Cognition：MemoryCard、EvidenceLink、PersonaDiff、RelationshipTimeline、GoalCard。
- Platform：PermissionRow、DevicePairingCard、OfflineBanner、SyncConflictCard。
- Feedback：LoadingSkeleton、EmptyState、ErrorState、Toast、ConfirmationDialog。

## Rules
组件接收明确的 view model，不自行查询 SQLite 或 DSH。所有异步操作暴露 loading/saving/success/error/pending 状态。危险操作（forget/delete/revoke）必须有清晰确认和结果回执。Live2D 热区不得覆盖键盘焦点、导航和 VoiceOver 元素。
