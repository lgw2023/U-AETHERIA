# P0 页面与用户流程覆盖矩阵

**状态：Proposed UX coverage baseline。** 本矩阵用于检查 P0 功能是否有明确 UI 入口、页面规格、流程、组件和状态。它不是视觉稿，也不代表页面已经实现。

## 1. P0 功能到页面映射

| Feature ID | 主页面 | 次页面/入口 | 用户流程 | 关键组件 | 主要状态 |
|---|---|---|---|---|---|
| ID-001 | Character Studio | First Run / Character List | [first-run](user-flows/first-run.md) | CharacterHeader、PersonaEditor、AssetPreview | Loading、Dirty、Saving、Conflict、Offline |
| DIA-001 | macOS Chat / iOS Chat | Pet Window Quick Entry | [dialogue](user-flows/dialogue.md) | DialogueTimeline、Composer、StreamingText | Accepted、Streaming、Tool Running、Interrupted、Unknown |
| DIA-002 | macOS Chat / iOS Chat | Turn/Operation Status | [dialogue](user-flows/dialogue.md) | InterruptControl、ToolProgress、OperationStatus | Cancel Requested、Cancelled、Unknown、Failed |
| MEM-001 | Memory Center / iOS Memories | Evidence Viewer | [memory-correction](user-flows/memory-correction.md) (view) | MemoryCard、EvidenceViewer、FilterBar | Empty、Stale、Restricted、Unavailable |
| MEM-002 | Memory Center | Operation Status | [memory-correction](user-flows/memory-correction.md) | MemoryDiff、ForgetConfirm、CleanupProgress | Correcting、Forgetting、Partial Failure、Completed |
| PER-001 | macOS Settings | Pet Window Permission Indicator | [permissions](user-flows/permissions.md) | PermissionRow、ObservationIndicator | Disabled、Active、Paused、Revoked |
| PER-002 | macOS Pet Window / Settings | User-initiated Share Action | [permissions](user-flows/permissions.md) | ShareAction、CaptureScopePreview、PermissionRow | Ready、Capturing、Processing、Expired、Revoked |
| PRO-001 | macOS Pet Window | macOS Settings / Proactive | [proactive](user-flows/proactive.md) | ProactiveToast、QuietHours、ChannelSelector | Pending、Delivered、Suppressed、Expired、DND |
| AVA-001 | Pet Window / Character Studio | Asset Preview | [avatar-outfit](user-flows/avatar-outfit.md) | AvatarStage、OutfitSelector、MotionPreview | Loading、Ready、Degraded、Unsupported、Failed |
| DEV-001 | iOS Companion | iOS Settings / [macOS Device Center](screens/macos-device-center.md) | [device-pairing](user-flows/device-pairing.md) | DeviceStatus、OfflineBanner、ConflictResolver | Awaiting Approval、Paired、Offline、Pending Local、Revoked |

## 2. 当前页面覆盖

已有页面规格：
- macOS：Pet Window、Chat、Character Studio、Memory Center、Settings、Device Center、Avatar Appearance Studio、Avatar & Asset Library；完整目录见 [页面索引](screens/README.md)。
- iOS：Companion、Chat、Memories、Settings、Avatar Experience。

需要在后续设计轮次补齐：
- Permission Center 中一次性屏幕分享的专门说明与撤权后清理状态；
- 首次启动流程与 Character Studio 的导航/返回关系；
- 页面级空、错误、离线、权限拒绝、冲突的线框稿。

## 3. P0 状态覆盖检查

| 状态 | macOS Chat | iOS Chat | Character Studio | Memory Center | Pet Window | iOS Companion | Settings |
|---|---|---|---|---|---|---|---|
| Loading | Required | Required | Required | Required | Required | Required | Required |
| Empty | Required | Required | Required | Required | N/A | Required | N/A |
| Saving/Processing | Required | Required | Required | Required | Delivery | Syncing | Required |
| Offline/Host Unavailable | Draft | Pending Local | Draft | Cached/Stale | Host status | Required | Host status |
| Permission Denied/Revoked | Capability state | Voice/Notify state | Asset/Voice state | Evidence Restricted | Required | Pairing state | Required |
| Conflict | Turn state | Draft conflict | Version conflict | Version conflict | N/A | Sync conflict | Settings conflict |
| Unknown Outcome | Turn/Tool | Turn/Tool | Save/Asset | Cleanup | Delivery | Sync | Provider/Pairing |

## 4. 设计交付状态

当前全部页面为 Markdown 低保真规格。Figma 尚未交付。每个页面进入 Approved 前需有 Figma Page/Frame、设计版本、主要画板尺寸、正常/空/加载/错误/离线/权限拒绝/冲突状态、关键流程原型、组件实例、Token、API/IPC 来源和无障碍标注。

## 5. 追踪规则

每个页面必须引用 Feature ID；每个交互流程必须引用页面和验收 ID；每个组件状态必须与 [交互状态规范](interaction-states.md) 一致。页面不能自行定义新的业务状态或权限语义。P1 的 VOI-001、PER-003 和未决 APNs 仅作为条件能力，不纳入 P0 必须成功的主流程；API/IPC 未映射的按钮应标注缺口，不能以页面规格代替接口。
