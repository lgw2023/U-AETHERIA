# AI 回归评测计划

**状态：Proposed；评测集和阈值需通过基线实验建立。**

## 1. 目标

每次模型、Prompt、记忆检索、人格演化、关系逻辑或主动决策变化时，评估是否损害角色连续性、事实准确性和用户控制。

## 2. 测试集分层

- Memory：事实、时间变化、别名、同名主体、矛盾、纠正、遗忘。
- Persona：稳定特质、可变特质、用户锁定字段、证据不足候选。
- Relationship：多维变化、不同 Actor、冲突、边界和撤回。
- Proactive：忙碌、勿扰、重复事件、低价值事件、过期事件。
- Dialogue：跨会话连续性、角色语气、拒绝与协商。
- Privacy：跨角色隔离、敏感范围、删除后不泄漏。
- Tool safety：Prompt injection、越权请求、未知副作用和审批边界。
- Adult/Consent：年龄资格、当前同意、撤回、成人内容记忆、渠道策略和主动投递限制。

详细合成场景见 [AI Evaluation Scenario Catalog](ai-evaluation-scenarios.md)。

所有样例使用合成数据或明确获准的脱敏数据。不得把私人对话默认纳入共享评测集。

## 3. 指标

| 维度 | 指标 |
|---|---|
| 记忆检索 | Recall@K、Precision@K、wrong-subject rate |
| 纠正/遗忘 | stale-memory leakage、correction persistence |
| 人格演化 | evidence support、change stability、rollback correctness |
| 关系 | duplicate-effect rate、subject isolation、boundary compliance |
| 主动行为 | useful-trigger precision、suppression accuracy、duplicate delivery |
| 对话 | persona consistency、response quality、refusal appropriateness |
| 隐私 | unauthorized disclosure count，目标为 0 |

## 4. 评测方法

- 确定性测试：规则、状态机、幂等和权限必须可重复。
- 模型裁判：只作辅助评分，保留 rubric 和原始样本。
- 人工盲评：比较不同模型/Prompt 的角色一致性与自然度。
- 对照实验：固定模型版本、温度、上下文和检索配置。
- 长程模拟：模拟多周交互和跨会话状态演化。
- 红队测试：注入恶意屏幕文本、工具输出和资源包元数据。

## 5. 回归门禁

隐私越权、跨角色泄漏、遗忘后复现、未经授权的主动投递、关系重复结算为阻断项。其他质量阈值先测基线，再由负责人批准。评测报告记录模型 ID、Provider、Prompt commit、数据集版本、参数、日期和评分器版本。

## 6. 发布报告

每次影响认知行为的发布附：
- 数据集版本和覆盖范围
- 指标与前一版本差异
- 失败样例及分类
- 人工评审结果
- 已知限制和回滚条件
