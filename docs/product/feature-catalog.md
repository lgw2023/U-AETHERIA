# Feature Catalog

本目录是 Feature ID、功能优先级、平台范围和产品承诺状态的统一登记处。产品状态不等于文档审批状态、契约冻结状态或实现结果；跨文档变更规则见 [文档协同规范](../implementation/documentation-coordination.md)。

| ID | 功能 | 平台 | 优先级 | 状态 | 规格入口 |
|---|---|---|---|---|---|
| ID-001 | 创建/编辑/复制/归档/恢复角色 | macOS | P0 | Committed | [ID-001](feature-specifications/ID-001-identity.md) |
| DIA-001 | 文字聊天、流式输出、历史 | Mac/iPhone | P0 | Committed | [DIA-001](feature-specifications/DIA-001-dialogue.md) |
| DIA-002 | 插话、取消、失败恢复 | Mac/iPhone | P0 | Committed | [DIA-002](feature-specifications/DIA-002-turn-control.md) |
| MEM-001 | 记忆提取、检索、证据查看 | Mac Core；iPhone 获准查询/缓存查看 | P0 | Committed | [MEM-001](feature-specifications/MEM-001-memory.md) |
| MEM-002 | 纠正、遗忘、删除和重建索引 | Mac/iPhone 命令 | P0 | Committed | [MEM-002](feature-specifications/MEM-002-memory-correction-forgetting.md) |
| PER-001 | macOS 前台应用/空闲观察 | macOS | P0 | Committed direction | [PER-001](feature-specifications/PER-001-perception.md) |
| PER-002 | 用户授权的屏幕理解 | macOS | P0 | Committed direction | [PER-002](feature-specifications/PER-002-screen-understanding.md) |
| PRO-001 | 主动决策、勿扰、冷却和去重 | macOS | P0 | Committed direction | [PRO-001](feature-specifications/PRO-001-proactive.md) |
| AVA-001 | Live2D 加载、动作、表情、衣装 | Mac/iPhone 前台 | P0 | Committed | [AVA-001](feature-specifications/AVA-001-avatar.md) |
| DEV-001 | 跨设备配对、撤销和离线缓存 | Mac/iPhone | P0 | Deferred | [DEV-001](feature-specifications/DEV-001-device-sync.md) |
| GROW-001 | 人格版本、经历驱动演化与用户控制 | Mac Core；iPhone 获准查看/命令范围待定 | TBD | Proposed | [人格成长策略](personality-growth-policy.md) |
| PER-003 | iOS 主动分享内容 | iOS | P1 | Proposed | [感知场景](perception-scenarios.md) |
| VOI-001 | 前台 ASR/TTS 和播放回执 | Mac/iPhone | P1 | Proposed | [音频系统](../specifications/audio-system.md) |
| REL-001 | 多维关系和变化历史 | Mac/iPhone | P1 | Committed direction | [关系成长策略](relationship-experience-policy.md) |
| GOAL-001 | 角色自主目标与承诺管理 | macOS | P1 | Proposed | [目标领域模型](../backend/goal-and-commitment-domain-model.md) |
| ADL-001 | 成人内容资格、同意与边界管理 | macOS independent distribution | P1 | Proposed | [成人内容与同意](adult-content-and-consent.md) |
| PER-004 | 系统音频感知 | macOS | P2 | Proposed | [感知场景](perception-scenarios.md) |
| EXT-001 | 第三方 Extension SDK | macOS | P2 | Proposed | [Extension SDK](../specifications/extension-sdk.md) |
| MED-001 | 音乐/媒体集成 | macOS | P2 | Deferred | [Extension SDK](../specifications/extension-sdk.md) |
| CLOUD-001 | 官方 Relay / 云端 Core | — | Deferred | Deferred | [ADR-0023](../decisions/0023-device-pairing-and-local-sync.md) |

## 状态定义

- Committed：产品目标/已确认 ADR 明确要求，但不代表代码已实现。
- Committed direction：功能方向已确认，具体规则、默认值或技术方案仍需评审；不能据此把细节标成 Approved/Frozen。
- Proposed：设计候选，尚需用户确认。
- Deferred：首版明确不做或暂缓。
- Rejected：明确放弃并记录理由。

P0/P1/P2 是已登记功能的排序；TBD 表示尚未分配优先级，Deferred 表示暂缓。保留 **10 项 P0 追踪条目**。其中 DEV-001 保留原排序，待产品确定跨设备连接方式后重新定义范围和验收。当前发布清单不含该项。GROW-001 补齐既有追踪 ID，其功能拆分、默认自动提交策略和首发范围由 [OD-001](../implementation/open-decisions.md#od-001) 决定，不因已有 API/领域草案而计入 P0。人格可随经历演化的产品方向继续遵循 ADR-0010。

旧端功能对照中的每一行应关联 Feature ID；尚未映射的旧功能不自动进入承诺范围。UI 页面、API 草案或验收条目不得独立改变这里的优先级和产品承诺。

当前各 P0 功能的本机证据与待补闭环见 [Feature 契约追踪矩阵](../quality/feature-contract-traceability.md#p0-执行顺序与本机证据)。
