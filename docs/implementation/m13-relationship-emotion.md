# M1.3 关系与情绪实测

本轮在 `a6d52de` 上增加关系事件账本和角色短期情绪账本。两者由 Mac Core 写入，共用精确证据引用，各自提交、审核、版本化与投影。

## 关系对象、审核与权限

- 关系键为 Owner、Character、Subject Actor 和 Scope。作用域可为角色私有或单一对话。对话作用域只接受该对话的事件。Owner 关系和同一角色下已确认的 External Actor 各自拥有版本链，同名角色和同名外部对象也各自独立。
- 显式授权一次评估会读取当前、已审核的 MemoryVersion，并核对两次已完成回合的 Owner 记录。外部主体夹具使用该角色已确认的稳定 ID。每个维度有独立候选和原因，接受时按关系、维度和来源去重。关系版本变化后，旧待审候选显示过时。
- 用户可查看前后状态与证据，接受、拒绝或用新的纠正事件清除有误的判断。纠正保留历史和已结算的来源。拒绝不会增加或降低状态；重复提出已拒绝的同一 MemoryVersion 返回原结果。
- 本机 Proposed Registry 验证了熟悉、信任和亲近三类可解释标签。标签只反映具体经历，缺证据的维度保持未知。实际工具回归覆盖存在 `trust` 和 `intimacy` 时 DSH 未获准的工具调用仍无副作用。私有关系审核入口不会处理同意写入，独立 Consent 边界仍由参考 Core 回归验证。

## 角色短期情绪

情绪使用角色自己的 Actor。候选基于审核过的共同活动，记录 `observed_at`、`received_at`、提交时间 `updated_at` 和绝对 `valid_until`。同一来源重试沿用原候选，换窗口不能延长旧事件。角色和用户情绪用途的请求按主体区分。

M1.3 的默认策略表最初为空。AVA-A24 为日常显式审核单独登记了 30 分钟的 `local-companion-hold-v1`。夹具用 `--emotion-test-windows` 加载本轮验证策略，每次评估显式选择策略和窗口。`window_hold` 在窗口内保留粗粒度标签，`window_fade` 在后半段给出低精度 `fading`，两者在边界返回 `unknown`。虚拟时钟覆盖两种策略。读取只计算投影，过期保持原版本和审计。暂停 Host 穿过有效期后，启动不会重放动作或消息，情绪不会进入新 Context。情绪候选和状态使用独立表。生产衰减函数和参数仍由 OD-004 决定。

## 证据与运行时

Core 复用 M1.1 的精确 Memory Projection，按目的保存授权人、权限代次和出处。M1.2 的只读快照复验模式扩展到本轮。纠正所依赖的记忆、遗忘与权限代次变化会留下失效记录。失效候选仍可审计，状态和证据内容按当前权限屏蔽。已失效的直接依赖用于判断迟到回复与后续对话投影；自然退化在下一回合重建时计算。

正常 DSH 请求维持原有上下文。只有 `--social-context` 试验方式会在现有 8,192 ASCII JSON 字节估算内加入精简标签，范围限定为当前角色的私有 Owner 关系和角色自身有效情绪。独立本机投影携带证据引用，DSH 试验载荷仅需标签和版本等最小字段。正式发送、预算优先级、删除传播和缓存清理由 OD-006、OD-027 审议。[私有 IPC](../specifications/process-ipc.md#m13-本机关系与情绪命令)

## 关系纠正与迟到回复

纠正事件在关系新版本和审核回执的同一事务中提交。Core 按 Owner、Character、Subject Actor、Scope、Dimension 查询该事件，识别当时已接受的旧候选。原关系事件、候选、消费记录和审核历史保留。普通接受更新只影响下一回合。单测在追加纠正事件后注入审核失败，验证原版本和原快照仍有效，再重试并核对同一审核键只产生一个纠正版本。

真实 macOS 回归先在暂停的 Provider 上看见旧 trust Context 产生的增量，再提交纠正并释放生成。Core 报告 `failed`，助手完整消息没有写入，轮询事件流不再返回旧增量。下一次 Provider 请求只含未纠正的 `familiarity` 和 `intimacy`，同名角色及单对话范围的 trust 保持有效。

冷对账回归在纠正事务提交后暂停真实 Core，等待原 DSH Session 持久化旧回复和 `completed` 终态，通过独立的只读 DSH Adapter 查证后强杀 Core。Host 启动新 Core，原回合从 `unknown` 收敛为 `failed`。原助手消息仍未写入，旧 Session 没有重放。[脱敏运行结果](../../m0/evidence/m13-social-macos.json)

## 审核过的合成样例

14 条关系标注用例中，4 条产生待审关系建议，分别覆盖两个维度共享经历、亲近与稳定外部主体；1 条单次事件证据不足，1 条无对应维度，1 条角色猜测被证据门禁阻断，7 条对话不生成种子记忆。最后七条包含礼貌、拒绝、沉默、离线、付费、使用频率与单个情绪词。6 条角色情绪标注用例中，散步和阅读产生两个不同模拟标签，其余覆盖无适用信号、用户情绪、角色自我推断和 Owner 偏好。虚拟时钟另外覆盖两种时间投影。用例用于验证业务门禁和状态语义，量表校准与现实有效性仍待评估。[关系合成数据](../../m0/tests/social_zh_cases.json) · [角色情绪合成数据](../../m0/tests/emotion_zh_cases.json)

## SQLite 与平台验证

`006.sql` 在同一数据库文件中从 v5 升至 v6。迁移失败注入验证 DDL 与版本号原子回滚，逐表核对原对话、Experience、Persona、Memory、审核和来源链接。复合外键和触发器拒绝跨 Owner、角色、主体及用途拼接。

- **Linux CI** 独立运行文档、协议、关系完整性及合成 Python/Node 夹具，包括虚拟时钟、迁移失败和纠正事务测试。本机同款测试通过 53 项运行库 Python、3 项 Node 对账、13 项 D6 夹具和 11 项参考 Core 夹具。
- **macOS 实测** 在 macOS 26.5.1 arm64、Python 3.12.13、Node 26.3.0、固定 DSH 0.2.2-rc.5 与 loopback 合成 Provider 下运行真实 Host/Core/DSH。强杀各进程后账本一致。合成 Provider 核对作用域、默认关闭、遗忘失效和停机过期。M0 至 M1.2 的独立 macOS 回归及 D6 真桥接探针通过。真实经过时间由停机试验验证，睡眠期间的时间跨越由虚拟时钟验证。[脱敏运行结果](../../m0/evidence/m13-social-macos.json)

```sh
python3.12 -B -m unittest discover -s m0/tests -v
npm ci --ignore-scripts --prefix m0/runtime
python3.12 -B -m m0.tests.social_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
```

M1.4 可从这两个独立、可失效的只读 Projection 着手做认知组合。关系维度、量表和呈现仍属于 OD-003，情绪基线、维度和衰减模型仍属于 OD-004。REL-001 的 P1 范围沿用现有目录。[未决事项](open-decisions.md)
