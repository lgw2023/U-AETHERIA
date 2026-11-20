# 实施路线与退出条件

本路线将 ADR 设计转化为可交付的验证阶段。阶段时间不作为承诺；排期取决于三个 Spike 和双平台实测。

## Gate 0：决策与契约冻结

交付：ADR-0001 至 ADR-0020 状态和依赖明确；进程拓扑、模块写入所有权、身份模型评审完成；Event/Command Schema 由 TypeScript 和 Python 同时验证；数据库草案经 M0 Spike 修订；上游版本和许可证清单完整。

退出条件：无未解决的 P0 边界冲突；所有“已确认”与“待验证”清楚区分。

## Spike A：DSH 专用运行时

验证陪伴专用 DSH_HOME/profile、SDK 请求、流式输出、插件调用、审批、取消、进程退出和与工作 DSH 隔离。记录实际 DSH commit、profile、插件清单、工具清单和数据目录。退出条件：不依赖开发机全局 PATH；不修改工作 DSH 配置；Agent 工具执行有可核验回执。

## Spike B：Live2D

先按 ADR-0005 用本机 YUI Origin、Lolita、Sister 做本机验证；公开包测试另用可分发模型。比较候选渲染封装，验证换装代次、首帧确认、动作映射、语音打断、窗口隐藏、睡眠恢复和 GPU/内存。退出条件：本机三套衣装各有结果，公开模型权利和双平台打包路径明确。

## Spike C：状态与记忆

验证稳定身份、跨会话召回、证据纠错、关系幂等、Outbox 恢复、遗忘和备份恢复。退出条件：同一事件重放无重复效果；不同 request_id 的相同文本各保留；用户修订优先；删除标记阻止旧备份复活。

## M0：工程骨架

Monorepo、CI、Electron Main/Renderer、Core API、DSH Adapter、SQLite Repository、日志/Trace、安装器最小路径。

## M1：角色认知

Identity、Personality、Memory、Relationship、Emotion、Goal、Commitment；先文字交互和模拟事件，再接真实 DSH。

## M2：桌面表现

Live2D Renderer、语义动作、衣装资源管理、Voice Provider、通道回执和桌面窗口。

## M3：感知

Windows/macOS Perception Provider、首次授权、撤权、事件过期、截图理解和敏感窗口排除。

## M4：主动行为

持久化 Scheduler、策略决策、勿扰、冷却、用户插话和任务事件适配。

## M5：发布与迁移

双平台签名安装、DSH 运行时获取、更新回滚、备份/恢复、旧端增量迁移、可分发资源审计。

## 发布门禁

- 两个平台分别完成安装、启动、退出、睡眠恢复和权限撤回。
- DSH 与工作环境隔离通过。
- 跨角色、删除、幂等、打断和工具未知状态测试通过。
- 公开资源清单与许可证核对通过。
- 空白用户环境可安装运行。
- 诊断包不包含未授权内容数据。
