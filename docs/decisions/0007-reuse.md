# ADR-0007 以具体能力和资源为单位复用上游

**状态**　提议，2026-11-20。混合复用与 DSH 的后端职责已确认，各项取用方式待审。

## 决策问题

几个上游都能生成角色回复、保存状态或显示桌宠。把四个 DSH 扩展一起安装，可能让一次任务触发两次通知，或让同一角色拥有互不相认的两份历史。另一方面，整套重写会放弃已有机制、夹具和本机调校。

## 提议

| 来源 | 首先取用的能力 | 边界与证据 |
| --- | --- | --- |
| DeepSeek Harness | Agent 会话与聊天、模型接入、命令执行、功能与扩展插件、Agent 配置 | 完整桌宠依赖 DSH。通过 SDK 发起请求，通过 DSH 管理扩展与配置，把执行结果关联到角色回合。[职责决策](0002-harness.md) · [官方架构](https://github.com/deepseek-ai/deepseek-harness/blob/2e39e70496aa02986ca6a820c5d497e816b69d7e/docs/architecture.md) |
| N.E.K.O | 旧数据读取、记忆证据链、Live2D 行为及本地回归样例 | 按模块评估封装或移植，代码、外壳、Cubism、用户模型及录音分项登记。[本机功能清单](../evidence/neko-local/FEATURES.md) · [第三方声明](https://github.com/Project-N-E-K-O/N.E.K.O/blob/d597dae4c862c57d7b45c4cd579313d3cd6a004b/static/libs/THIRD_PARTY_NOTICES.md) |
| dsh-pet | 把会话事件归并为工作状态、通知和表现时机 | 接到唯一的主动投递入口，复用代码时单列文件和依赖。[会话监听源码](https://github.com/PC2005-cloud/dsh-pet/blob/fb38ce620576f5ed3735a99536d2b1a4a9eb313f/dsh-pet/src/host/plugin/session-watch.ts) |
| Whale Galgame | 任务类别、来源过滤、跨工作区的里程碑信号 | 关系由 Core 按共同经历结算。固定提交的代码和文档采用 MIT，22 张默认图像另列 CC BY-NC-SA 4.0。内嵌图像也有相应条款。[机制说明](https://github.com/JAdpp/dsh-whale-galgame/blob/bdfe1e481815b6292f48b3badb6c037ae7df4bca/docs/mechanics.md) · [分项许可](https://github.com/JAdpp/dsh-whale-galgame/blob/bdfe1e481815b6292f48b3badb6c037ae7df4bca/LICENSE.md) |
| Adult Tension | 意愿、边界、状态随经历变化的设计 | 日常互动按实际经历推进，剧情可作为独立玩法。先依需求自行实现，复制具体文件前核对相应授权。[固定版本说明](https://github.com/daha1216/dsh-adult-tension/blob/e30bef40688d5da1cd8d9afecf98c4ec21385bfb/README.md) |
| Digital Sweet Heart | 角色编辑字段、按需媒体请求 | 上游安装脚本生成独立 profile。新端编辑统一提交至 Core，媒体单独授权。[配置脚本](https://github.com/dalintian/dsh-means-digital-sweet-heart/blob/24796d4666e40417a5b2bf7cb29cde37ab900ba4/scripts/postinstall.cjs) |

每次引入代码或素材，记录来源提交、文件、改动、许可证、署名和预定发布渠道。个人已有资源与可公开分发的演示资源分别建清单。上游升级以固定版本的契约测试决定是否跟进。

## 取舍与验证

### 本地快照给出的复用边界

- Adult Tension 的事务测试分别覆盖丢回执后重试、同一请求 ID 携带不同输入、基于过期状态提交。拟把这三种行为作为角色关系写入的独立验收要求。沿用相同请求 ID 但输入不同应报冲突，不能返回上一次的成功结果。[事务测试](https://github.com/daha1216/dsh-adult-tension/blob/e30bef40688d5da1cd8d9afecf98c4ec21385bfb/tests/core/test_transactions.py)
- Whale Galgame 会根据 Harness 用量累计好感。桌宠可以取其任务归类和自身来源过滤，角色信任的结算仍须找到真实互动依据。Digital Sweet Heart 已有独立浏览器状态，直接嵌入其聊天面板会形成第二个历史来源。建议只接编辑字段和媒体意图。[Whale 机制](https://github.com/JAdpp/dsh-whale-galgame/blob/bdfe1e481815b6292f48b3badb6c037ae7df4bca/docs/mechanics.md) · [Sweet Heart 浏览器状态](https://github.com/dalintian/dsh-means-digital-sweet-heart/blob/24796d4666e40417a5b2bf7cb29cde37ab900ba4/lib/types/client/model.js)
- dsh-pet 的会话监听与播放反馈可以分开验证。用同一任务事件驱动一次表现，模拟渲染失败，检查任务仍然完成、动画记录失败、关系状态没有额外增长。[会话监听](https://github.com/PC2005-cloud/dsh-pet/blob/fb38ce620576f5ed3735a99536d2b1a4a9eb313f/dsh-pet/src/host/plugin/session-watch.ts) · [播放回执](https://github.com/PC2005-cloud/dsh-pet/blob/fb38ce620576f5ed3735a99536d2b1a4a9eb313f/dsh-pet/src/shared/playback.ts)

### 组合验证

整包复用适合快速观察原始体验，成本集中在 UI、模型路由、权限与存档冲突。逐项复用需要写适配和维护映射，换来同一角色只有一处写入、一处呈现。用合成角色让工作事件重发、用户中途改称呼、换衣装并打断播报，核对窗口数、模型来源、回复数、语音停止及关系结算。若某能力只能通过原包提供，用隔离 profile 重新评估其数据可见范围。原插件共装情况按已有六组配对试验单独记录。[配对试验设计](../evidence/desktop-planning/总体设计.md)
