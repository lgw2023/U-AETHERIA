# macOS / iOS 能力矩阵

| 能力 | macOS Host | iPhone Client | 数据权威 |
|---|---|---|---|
| 人格/记忆/关系 | 完整管理 | 浏览与提交修改命令 | Mac Core |
| DSH Agent | 专属运行时 | 不运行 | Mac |
| Live2D | 桌面常驻/互动 | App 前台 | 资源包与 Core 状态 |
| 全局前台应用感知 | 授权后 | 不支持等价能力 | Mac |
| 屏幕理解 | 用户授权采集 | 用户主动分享/选择 | Mac Core 接收获准内容 |
| 语音 | 系统设备/Provider | 前台录音和播放 | Core 记录回执 |
| 主动行为 | 本地 Scheduler/Proactive | 展示已授权通知 | Mac 决策 |
| 离线 | 可本地运行 | 缓存和草稿 | Mac 权威状态 |
| 系统通知 | macOS | APNs/本地通知 | Core 产生通知意图 |

## iOS 明确不承诺

- 静默读取其他 App 的全部屏幕内容。
- 全局键鼠活动监测。
- 永久在线的后台 Agent。
- 在 App 退出后运行 Live2D。
- Mac 离线时完整人格推理和权威记忆更新。
- 将 APNs 当作可靠定时任务或心跳。

## 能力报告

客户端连接时报告 OS 版本、应用版本、API 版本和 capability set。每个 capability 状态为 available、not_authorized、unsupported、temporarily_unavailable 或 degraded，并给出用户可理解的原因。服务端不可将客户端声明的能力当作授权证明。
