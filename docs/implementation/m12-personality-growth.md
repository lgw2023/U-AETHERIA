# M1.2 人格成长引擎实测

M1.2 在 `e1c0091` 基线上增加 Core 人格版本、成长建议、人工审核和安全回滚。普通角色创建及已有角色升级初始化为空白 v1；角色资料继续由 Identity 持有。一次审核提交一个有明确场景的字段变更。用户可在私有本机接口查看差异和依据、修改候选、接受、拒绝、锁定、暂停、手动编辑和回滚。

## 本机写入与证据

1. Owner 在 M1.1 选取 Experience 来源，审核并提交 MemoryItem。M1.2 还要求显式批准该 MemoryVersion 用于成长评估。
2. Core 对 Memory Projection 做精确查询，校验 Owner、Character、角色 Actor、范围、权限版本、有效时间及遗忘标记。获准的 Fact 表示 Owner 明确观察到的角色行为，Summary 可表示双方共同完成的事件。Core 核对原始事件是否实际支持当前获准断言，向反思适配器只提供批准后的材料和引用。
3. 本机中文适配器 `growth-zh-1` 从闭集句式提出兴趣、习惯、表达风格、互动偏好、自我定位和核心性格建议。每项建议需要两个不同回合；核心字段夹具需要三个。一次回合在同一建议中只计一次。一个角色字段只消费同一来源一次，已拒绝和已回滚的建议仍占用原记录。
4. 用户审核时校验当前版本、基线版本、候选版本、字段策略、锁和证据。开发夹具可显式启用自动提交策略，普通 Host 没有该操作入口。自动提交若抢先完成，基于旧版本发起的明确字段编辑会保留用户选择，前提是中间版本都来自自动提交。遇到另一次用户改动，Core 返回版本冲突。

生成原因是便于核对、按固定规则得出的解释。独立回合证明断言在多个已记录回合出现，无法进一步证明真实世界中的观察彼此独立。对认可后新增同义证据的使用仍受 M1.1 精确 MemoryVersion Source Links 约束。Reflection 和 Model、说话者对自己或第三方的偏好、临时情绪、拒绝、沉默、付费或使用频率均不进入本轮成长规则。

[引擎契约](../backend/personality-evolution-engine.md) · [本机 IPC](../specifications/process-ipc.md#m12-本机人格命令)

## 迁移与回滚

`005.sql` 将原库 v4 原地升级到 v5。迁移回填现有角色的 Persona 和初始版本，所有旧 operation、历史、Experience、Memory、Evidence 和审核行保持原值。注入失败后版本仍为 v4，事务未留下 Persona 表。v5 写入后恢复旧程序需按前向修复或备份恢复流程处理。

回滚产生新版本，保存当前父版本、`restored_from`、审核者和字段差异。字段值继续引用原始引入版本，派生值按当前记忆版本和权限重新验证。纠正、遗忘、过期或撤权会使依赖字段退出视图，历史审阅会屏蔽失效值、理由及证据。字段锁、暂停、记忆 Tombstone 和证据消费账本都独立于人格版本。

[编号迁移](../../aetheria_m0/migrations/005.sql) · [运行库实体](../database/entity-model.md#m12-运行库映射)

## macOS 真实 DSH

环境为 macOS 26.5.1 arm64、Python 3.12.13、Node 26.3.0、锁定的 `@deepseek-ai/dsh@0.2.2-rc.5` 和 loopback 合成 Provider。测试在新状态目录启动独立 Host、Core 和 DSH。合成输入经真实对话链提交，Owner 分别授权提取与成长评估。

- 两个会话共用同一角色级 v2 和 Persona Hash。同名复制角色只有自己的空白 v1。
- 分别强杀 DSH、Core、Host，当前版本、待审建议、证据、版本列表和审核一致。重新构建后 Provider 收到同一人格快照。
- 流式生成中遗忘原始记忆，Core 停止派发旧上下文，丢弃仍在本机缓冲的片段，拒绝晚到的完整回复。已在旧快照下提交的助手回复从后续 DSH 历史投影排除，保留权威会话账本。
- 回滚保留 v1–v5，Forget 后的回滚及权限代次变化后的回滚都未重新注入派生值。现有 v4 记忆使用原始 ID 继续查询。

本机以 `start --persona-context` 显式开启发送。默认 Context 只记录人格版本元数据，发送范围和排序照旧；试验模式把获准字段计入现有 8,192 ASCII JSON 字节估算。它保留 OD-006 的正式决策空间。过滤依据为持久记录中的直接 Persona 依赖。跨回合转述、人工重录和已发送数据的生命周期与清理继续由 OD-027 处理。

[脱敏 macOS 结果](../../m0/evidence/m12-persona-macos.json) · [Context 契约](../backend/cognitive-context-assembly.md)

## 合成中文评测

26 个独立样例中，有 10 个标注为具备足够角色观测。规则覆盖 8 个；两例改写句式没有形成 Seed Memory，也就没有产生建议。所有百分比均来自固定夹具。

| 指标 | 本轮结果 | 分母口径 |
| --- | --- | --- |
| Candidate Precision | 8/8 | 已提出建议正确匹配字段和主体 |
| Candidate Recall | 8/10 | 标注应形成建议的样例 |
| Evidence Coverage | 8/8 | 已提出建议完整绑定获准版本和预期独立回合 |
| Wrong Subject Rate | 0/8 | 已提出建议 |
| Duplicate Evolution Rate | 0/8 | 重复提议后新增候选 |
| Stale Candidate Rejection Rate | 3/3 | 人格版本已变后尝试采纳 |
| User Edit Conflict Rate | 0/2 | 明确编辑后被候选覆盖 |
| Rollback Integrity | 4/4 | 普通回滚、纠正、遗忘、撤权 |

这组样本验证门禁与版本行为，通用中文理解和真实反思质量仍需更大、独立标注的评测。单测另外覆盖两种写入先后顺序和同时写入的 SQLite 竞争。

[评测数据](../../m0/tests/persona_zh_cases.json) · [逐例与指标](../../m0/evidence/m12-persona-evaluation.json)

## 复现

```sh
python3.12 -B -m unittest discover -s m0/tests -v
python3.12 -B -m m0.tests.persona_evaluation
npm ci --ignore-scripts --prefix m0/runtime
python3.12 -B -m m0.tests.persona_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
```

Linux CI 独立执行合成 Python、Node 和文档契约检查。本机通过 40 个运行库 Python 测试、3 个 Node 对账测试、13 个 D6 夹具和 11 个参考 Core 夹具。macOS 分别通过 M0、M0.1、M0.2、M1.0、M1.1 和 M1.2 真实 DSH 回归，以及 D6 桥接探针。v5 的 50,000 回合历史重建 Hash 一致，DSH 独立冷读完成 18 个基准场景。[完整回归入口](../../m0/README.md)

## 后续阶段门槛

M1.3 可从带权限和证据的只读人格视图、本机可审计的候选处理契约起步。OD-001 仍须决定字段默认模式、确认与锁定粒度及 GROW-001 首发范围。OD-002 仍须决定记忆晋升与纠正策略，OD-006 决定正式注入和预算。跨设备、Provider、备份和物理清理须单独依 OD-027 验证；公开 Persona 审核路由和分页契约经过 OD-021 冻结。
