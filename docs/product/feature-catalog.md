# Feature Catalog

状态：Proposed 表示需要产品负责人逐项确认；Committed 表示由现有选择/ADR 明确要求；Deferred 表示不在首发范围。

| ID | 功能 | 平台 | 优先级 | 状态 | 规格入口 |
|---|---|---|---|---|---|
| ID-001 | 创建/编辑/复制/归档角色 | macOS | P0 | Committed | [ID-001](feature-specifications/ID-001-identity.md) |
| DIA-001 | 文字聊天、流式输出、历史 | Mac/iPhone | P0 | Committed | [DIA-001](feature-specifications/DIA-001-dialogue.md) |
| DIA-002 | 插话、取消、失败恢复 | Mac/iPhone | P0 | Committed | [DIA-002](feature-specifications/DIA-002-turn-control.md) |
| MEM-001 | 记忆提取、检索、证据查看 | Mac | P0 | Committed | [MEM-001](feature-specifications/MEM-001-memory.md) |
| MEM-002 | 纠正、遗忘、删除和重建索引 | Mac/iPhone 命令 | P0 | Committed | [MEM-002](feature-specifications/MEM-002-memory-correction-forgetting.md) |
| PER-001 | macOS 前台应用/空闲观察 | macOS | P0 | Committed direction | [PER-001](feature-specifications/PER-001-perception.md) |
| PER-002 | 用户授权的屏幕理解 | macOS | P0 | Committed direction | [PER-002](feature-specifications/PER-002-screen-understanding.md) |
| PRO-001 | 主动决策、勿扰、冷却和去重 | macOS | P0 | Committed direction | [PRO-001](feature-specifications/PRO-001-proactive.md) |
| AVA-001 | Live2D 加载、动作、表情、衣装 | Mac/iPhone 前台 | P0 | Committed | [AVA-001](feature-specifications/AVA-001-avatar.md) |
| DEV-001 | iPhone 配对、撤销和离线缓存 | Mac/iPhone | P0 | Committed | [DEV-001](feature-specifications/DEV-001-device-sync.md) |
| PER-003 | iOS 主动分享内容 | iOS | P1 | Proposed | perception |
| VOI-001 | 前台 ASR/TTS 和播放回执 | Mac/iPhone | P1 | Proposed | voice |
| REL-001 | 多维关系和变化历史 | Mac/iPhone | P1 | Committed direction | character-growth |
| GOAL-001 | 角色自主目标与承诺管理 | macOS | P1 | Proposed | goal-autonomy-engine |
| ADL-001 | 成人内容资格、同意与边界管理 | macOS independent distribution | P1 | Proposed | adult-content-and-consent |
| PER-004 | 系统音频感知 | macOS | P2 | Proposed | perception |
| EXT-001 | 第三方 Extension SDK | macOS | P2 | Proposed | extensions |
| MED-001 | 音乐/媒体集成 | macOS | P2 | Deferred | extensions |
| CLOUD-001 | 官方 Relay / 云端 Core | — | Deferred | Deferred | ADR-0023 |

## 状态定义

- Committed：产品目标/已确认 ADR 明确要求，但不代表代码已实现。
- Proposed：设计候选，尚需用户确认。
- Deferred：首版明确不做或暂缓。
- Rejected：明确放弃并记录理由。

旧端功能对照中的每一行应关联 Feature ID；尚未映射的旧功能不自动进入承诺范围。
