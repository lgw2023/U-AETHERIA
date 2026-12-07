# Feature Specifications

本目录为按 Feature ID 维护的功能级产品规格。Feature Catalog 决定功能状态和优先级；本文档描述行为、边界和验收，不代表已实现。

## P0 Committed Features

- [ID-001 角色身份与生命周期](ID-001-identity.md)
- [DIA-001 文字对话与历史](DIA-001-dialogue.md)
- [DIA-002 回合控制、插话与失败恢复](DIA-002-turn-control.md)
- [MEM-001 记忆提取、检索与证据查看](MEM-001-memory.md)
- [MEM-002 记忆纠正、遗忘与删除](MEM-002-memory-correction-forgetting.md)
- [PER-001 macOS 前台应用/空闲观察](PER-001-perception.md)
- [PER-002 用户授权的屏幕理解](PER-002-screen-understanding.md)
- [PRO-001 主动决策与投递](PRO-001-proactive.md)
- [AVA-001 Live2D 角色表现](AVA-001-avatar.md)
## 暂缓的跨设备功能

- [DEV-001 Mac/iPhone 配对与同步](DEV-001-device-sync.md)（待产品确定连接方式和验收）

## 规格维护规则

- 每份规格使用唯一 Feature ID；不能用模块名替代产品功能 ID。
- 功能拆分、合并或改变优先级时，先更新 Feature Catalog，再更新规格和追踪矩阵。
- 每个 Committed P0 Feature 必须覆盖主流程、状态、UI、API/IPC、数据、权限、异常、验收。
- 若某接口尚未定义，明确写 TBD，不用“后端处理”模糊带过。
- 规格 Approved 与代码 Implemented/Verified 是不同状态。
