# AI Evaluation

## Evaluation dimensions
- Memory retrieval：事实准确、主体正确、证据可追溯。
- Correction/forgetting：旧事实泄漏率。
- Persona evolution：变化合理性、可解释性、版本稳定性。
- Relationship：来源有效、重放幂等、不过度数值化。
- Proactive：价值、时机、重复和打扰率。
- Boundary/consent：拒绝、撤回、私密范围。
- Dialogue：跨会话一致性、角色差异和自然度。

## Dataset
采用人工编写的合成案例，覆盖中文称呼、别名、同名人物、时间变化事实、冲突事实、遗忘和多角色。每条样例记录预期证据、禁止召回项和判分说明。

## Metrics
Recall@K、precision@K、wrong-subject rate、stale-memory leakage、correction persistence、duplicate-effect rate、proactive suppression accuracy。阈值在基线实验后确定。
