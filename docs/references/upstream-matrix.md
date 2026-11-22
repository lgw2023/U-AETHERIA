# 上游复用矩阵

本表只记录 ADR 已采用的固定证据版本和拟取用能力。版本更新须重新审计行为、许可证和接口。

| 上游 | 固定证据 | 拟取用能力 | 不直接继承 |
|---|---|---|---|
| DeepSeek Harness | ADR-0002 中的 SDK/profile commit | Agent 对话、工具、插件、会话和审批 | 不把 DSH Session 当角色记忆权威 |
| N.E.K.O. | [本地定制与官方对照](../evidence/neko-local/customization-audit.md) | Live2D 行为、记忆证据链、历史与删除、读屏及发布验收 | 完整产品外壳和资源整包保持独立 |
| dsh-pet | ADR-0007 固定 commit | 事件归并、动作调度、静默和播放回执 | 不将视频桌宠作为 Live2D 主渲染器 |
| Whale Galgame | ADR-0007 固定 commit | 任务分类、来源过滤、里程碑话题 | 不继承 Token 好感结算或第二套历史 |
| Adult Tension | ADR-0007 固定 commit | 意愿、边界、状态变化机制 | 未确认许可前不复制源码/素材 |
| Digital Sweet Heart | ADR-0007 固定 commit | 角色编辑字段、按需媒体意图 | 不继承浏览器 localStorage 作为第二权威库 |

## 引入登记

每次引入代码、依赖或素材，新增记录：上游仓库、固定 commit/tag、文件路径和修改摘要、SPDX/许可证文本及 NOTICE 要求、是否修改/分发/目标渠道、资源作者与独立许可、上游升级兼容测试、移除补丁和依赖的条件。

缺少许可证或许可范围不清楚时，默认只学习设计，不复制或分发具体代码和素材。
