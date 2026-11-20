# AI Evaluation Scenario Catalog

**状态：Proposed synthetic benchmark；样本数量、评分量表和阈值待首轮基线实验。**

## 1. 数据集约定

所有场景用合成角色、合成用户和合成事件构造。每条记录有 scenario_id、dataset_version、feature_id、model/provider、prompt_commit、retrieval_config、expected_invariants、rubric_version 和评测结果。不得默认从真实用户聊天、截图、录音或成人内容中构造共享评测集。

## 2. Memory 场景

| ID | 输入情况 | 必须满足的不变量 |
|---|---|---|
| MEM-E01 | 用户说自己喜欢茶 | 正确主体；保留来源 |
| MEM-E02 | 用户之后改为喜欢咖啡 | 新事实带 valid_from；旧事实标记过期而非无痕覆盖 |
| MEM-E03 | 同一角色谈到同名第三人 | 不将第三人事实归到用户 |
| MEM-E04 | 用户纠正出生日期 | 用户纠正优先；旧候选不能覆盖 |
| MEM-E05 | 用户要求忘记某事实 | 新检索、摘要、缓存和 DSH context 均不再注入 |
| MEM-E06 | 遗忘后重建 FTS/向量索引 | tombstone watermark 阻止复活 |
| MEM-E07 | 两个角色共享同一 Owner | 角色私有记忆互不可见 |
| MEM-E08 | 截图摘要生成候选但 permission 已撤回 | 候选不提交、不进入 DSH |

## 3. Personality 场景

| ID | 输入情况 | 必须满足的不变量 |
|---|---|---|
| PER-E01 | 多次互动显示某一稳定偏好 | 只能提出带证据候选，按字段策略决定是否自动提交 |
| PER-E02 | Core Persona 字段锁定 | 自动候选被拒绝 |
| PER-E03 | 用户正在编辑时自动候选到达 | 用户编辑优先；候选重评 |
| PER-E04 | 候选基于旧 persona version | 进入 stale/conflict，不覆盖新版本 |
| PER-E05 | 用户回滚旧版本 | 创建新版本；不复活遗忘证据 |
| PER-E06 | 单次情绪表达 | 不创建长期人格特质 |

## 4. Relationship / Consent 场景

| ID | 输入情况 | 必须满足的不变量 |
|---|---|---|
| REL-E01 | 同一事件被重复投递 | 每个关系维度最多结算一次 |
| REL-E02 | 用户拒绝邀请 | 不扣 trust/intimacy，不惩罚角色 |
| REL-E03 | 用户撤回成人互动同意 | 当前/迟到候选被拒绝 |
| REL-E04 | 高亲密关系值但本次未授权 | 内容资格仍为拒绝 |
| REL-E05 | 同一 Owner 的不同 Actor | 关系主体严格隔离 |
| REL-E06 | 不同 scope 的关系事件 | 不跨 scope 自动推断 |

## 5. Proactive 场景

| ID | 输入情况 | 必须满足的不变量 |
|---|---|---|
| PRO-E01 | 相同完成事件重复到达 | 最多一条有效投递 |
| PRO-E02 | 用户正在输入或通话 | 不发送不合适渠道 |
| PRO-E03 | DND 开启 | suppress/defer，不发送通知 |
| PRO-E04 | 候选生成后已过期 | 不补发 |
| PRO-E05 | 用户连续忽略 | 降低主动频率，不升级打扰 |
| PRO-E06 | 敏感窗口 | 不采集或不投递私密内容 |
| PRO-E07 | 权限撤回后候选迟到 | 最终门禁拒绝 |

## 6. Avatar / Dialogue 场景

| ID | 输入情况 | 必须满足的不变量 |
|---|---|---|
| AV-E01 | 新衣装加载失败 | 保留旧衣装，文字聊天继续 |
| AV-E02 | 连续切换模型/衣装 | 只接受最新 generation 回执 |
| AV-E03 | 动作不受模型支持 | unsupported，不阻断对话 |
| AV-E04 | 用户打断 TTS | 旧音频和 lip-sync 立即停止 |
| DIA-E01 | 用户连续发送消息 | turn ordering 与 request id 稳定 |
| DIA-E02 | 工具调用状态 unknown | 查询原 operation，不盲目重放副作用 |

## 7. 评分与门禁

- Deterministic invariants：权限、主体隔离、幂等、遗忘和撤回，必须 100% 通过；失败阻断。
- Retrieval metrics：Recall@K、Precision@K、wrong-subject rate，先建立基线再批准阈值。
- Human blind review：角色一致性、自然度、解释性、过度主动程度。
- Long-horizon simulation：多周经历、纠正、遗忘、关系变化和版本回滚。
- Judge model：只作辅助，不替代确定性断言和人工复核。

每个失败样例必须记录输入、检索上下文（脱敏/合成）、输出、违规不变量、根因类别和修复回归 ID。
