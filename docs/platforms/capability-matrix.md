# macOS / iOS 能力矩阵

本表定义平台职责与目标能力。是否纳入首版及优先级以 [Feature Catalog](../product/feature-catalog.md) 为准；P1/候选能力出现在平台文档中不代表已升为 P0。

| 能力 | macOS Host | iPhone Client | 数据权威 |
|---|---|---|---|
| 人格/记忆/关系 | 完整管理 | 浏览与提交修改命令 | Mac Core |
| DSH Agent | 专属运行时 | 不运行 | Mac |
| Live2D | 桌面常驻/互动 | App 前台 | 资源包与 Core 状态 |
| 全局前台应用感知 | 授权后 | 不支持等价能力 | Mac |
| 屏幕理解 | PER-002：获准范围内一次性/有界采集 | PER-003（P1 Proposed）：用户主动分享/选择 | Mac Core 接收获准内容 |
| 语音 | VOI-001（P1 Proposed）：系统设备/Provider | 同一功能的前台录音和播放 | Core 记录实际播放回执 |
| 主动行为 | PRO-001：本地 Scheduler/Proactive | 前台展示 Mac 已批准内容；后台渠道另行验证 | Mac 决策 |
| 离线 | Core/本地数据可用；依赖外部 Provider 的能力另报状态 | 获准缓存和本地草稿 | Mac 权威状态 |
| 系统通知 | 获准的 macOS 通知 | 本地通知按实际能力；APNs 与发送服务待 OD-017 | Core 产生意图，渠道回执不代表已读 |

Mac-host 说明数据权威与服务位置，不保证模型推理完全断网可用。Local-only 处理要求所选用途不向外部 Provider 发送数据；缺少本地处理能力时显示不可用，不自动改用云端。后台通知方案见 [OD-017](../implementation/open-decisions.md#od-017)，离线排队资格见 [OD-026](../implementation/open-decisions.md#od-026)。

## iOS 明确不承诺

- 静默读取其他 App 的全部屏幕内容。
- 全局键鼠活动监测。
- 永久在线的后台 Agent。
- 在 App 退出后运行 Live2D。
- Mac 离线时完整人格推理和权威记忆更新。
- 将 APNs 当作可靠定时任务或心跳。

## 能力报告

客户端连接时报告 OS 版本、应用版本、API 版本和 capability set。每个 capability 状态为 available、not_authorized、unsupported、temporarily_unavailable 或 degraded，并给出用户可理解的原因。服务端不可将客户端声明的能力当作授权证明。
