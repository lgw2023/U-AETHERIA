# 信息架构

本页覆盖完整设计地图，P0/P1/P2 与 Committed/Proposed 以 [Feature Catalog](../product/feature-catalog.md) 为准。语音、完整关系/目标管理、iOS 主动分享和扩展管理的页面入口不自动成为 P0 交付承诺；按本版本 capability 显示。

## macOS 导航

主导航：
1. Companion / 桌宠：当前角色、Live2D、状态、快捷互动。
2. Chat：完整对话、历史、附件、语音和工具进度。
3. Character Studio：角色卡、人设、外观、衣装、动作、声音。
4. Memory Center：事实、经历、来源、纠正、遗忘。
5. Growth：人格版本、关系、情绪、目标和承诺。
6. Perception & Proactive：观察来源、授权、主动策略、勿扰。
7. Extensions：DSH 模型、插件、工具和权限。
8. Devices：iPhone 配对、设备撤销和同步状态。
9. Settings：数据、备份、Provider、隐私、诊断和外观。

窗口可以独立打开，但所有窗口通过同一 Core 的 character_id/conversation_id 共享权威状态。桌宠紧凑窗只展示当前上下文，不创建独立对话。

## iPhone Tab

- Companion：角色、当前状态、Live2D 前台展示、主动消息入口。
- Chat：对话、历史、语音、附件。
- Memories：重要事实、共同经历、人格变化摘要及纠正入口。
- Settings：Mac 配对、缓存、通知、隐私和本地 Owner/设备操作；首版不要求云账号。

iPhone 不承载 DSH 插件管理、全局感知设置和完整资源管理器；可提供只读状态及跳转提示。

## 页面层级

每个页面都必须明确：进入条件、当前 character_id、数据来源、写入 API、权限要求、空/加载/错误/离线状态、返回路径和可访问性标签。多角色切换必须显示当前角色身份，避免在不同窗口隐式切换。
