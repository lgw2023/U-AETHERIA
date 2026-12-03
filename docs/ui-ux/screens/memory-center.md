# Memory Center

**Feature IDs:** MEM-001, MEM-002  
**状态：Proposed UI contract。**

## macOS 快捷聊天入口

AVA-A5 已接通本机角色记忆窗口。用户在当前绑定会话选择有 Core 来源的已提交消息，显式提取后分别编辑、接受或拒绝候选。有效记忆提供关键词、分页、版本、主体和获准来源，可纠正或在本机停止使用。支持的编辑值沿用当前提取规则。窗口内草稿在校验失败和同一绑定内重新读取时保留。切换绑定会清除旧内容。打开、重连和冲突后的显示以 Core 重读结果为准。[操作说明](../../../spikes/avatar/pet/README.md#选择消息并管理角色记忆) · [本机验收](../../quality/avatar-a5-memory-acceptance.md)

快捷聊天显示当前 Host 模式。选择进行中或已结束的回合并点 **查看回合记忆依据**，可核对该回合绑定的记忆版本、当前有效性及获准来源。依据窗口按点击读取。纠正后旧回合保留当时的版本号，停止使用后撤下内容和来源。审核与纠正仍在 **角色记忆** 中执行。[本机预览操作](../../../spikes/avatar/pet/README.md#ava-a6-本机认知预览)


## 目的

让用户查看角色记住了什么、依据是什么，并能纠正、遗忘和删除。

## 列表与过滤

过滤维度：Memory Type、Subject Actor、时间范围、来源、有效状态、visibility scope。列表显示摘要、类型、最后更新时间、有效期、来源数量和状态；不在列表直接展示高敏原文。

## 详情结构

- Content：当前有效内容、事实/反思标识、置信说明。
- Provenance：来源事件、Evidence 引用、观察/接收时间、主体和 scope。
- Validity：valid_from/valid_until、冲突事实和 superseded 版本。
- Dependencies：摘要、反思、索引和 DSH context generation 的派生关系。
- History：用户纠正、系统候选、提交和遗忘事件。

## 操作

- Correct：输入更正内容和原因；预览 before/after；提交当前资源版本（现有 REST 草案使用 If-Match）。
- Forget：停止使用该认知，创建 tombstone，并展示派生清理阶段。
- Delete Source：删除所选原始来源；说明是否影响其他 MemoryItem。
- Export：仅导出用户选择的数据类别，显示敏感等级和资源引用。

Forget/Delete 的目标交互是关联 operation_id，分别展示“请求已受理”“已停止使用”“相关数据清理中”“部分设备待同步”和适用范围内“清理完成”。高级详情可显示 tombstone、索引、缓存、DSH context 等消费者回执；普通页面不要求用户理解内部阶段名。逻辑失效后即停止自动使用，不能等待所有离线设备上线才生效；清理未齐时也不能声称全部完成。

当前 OpenAPI 的 Operation 只有总体状态，尚未定义上述逐阶段/消费者回执；Delete Source 也没有公开操作。这里定义的是 UX 目标，完整映射由 [OD-021](../../implementation/open-decisions.md#od-021) 收拢。外部 Provider 清理与本机/配对设备清理分别报告。

## 状态

Loading、Empty、Filtered Empty、Unavailable、Stale、Correcting、Conflict、Forgetting、Partially Failed、Completed。部分清理失败时提供重试/查看详情，不伪装成功。

## 隐私与无障碍

Evidence Viewer 每次按 owner/character/actor/scope 重新授权。敏感原文需要用户主动打开；不自动预览截图/录音。键盘与 VoiceOver 支持全部操作；危险操作明确说明影响范围。

## API

| 用户动作 | 当前 OpenAPI operationId | 当前映射/缺口 |
|---|---|---|
| 搜索/查看 | searchCharacterMemories / getCharacterMemory | 只读取当前获准投影；原始 Evidence 按独立授权获取 |
| 纠正 | correctCharacterMemory | Idempotency-Key 与 If-Match 已声明；Request ID/版本响应映射仍需按统一标准收敛 |
| 遗忘 | forgetCharacterMemory | Idempotency-Key 已声明，当前请求没有 If-Match/expected_version；不能由页面自行添加未定义字段 |
| 查看处理进度 | getOperation | 总体 Operation 已有；逐消费者与跨设备清理进度待建模 |
| 删除原始来源/按范围导出 | 未完整映射 | 不借用 Forget 代替删除或导出 |

版本、幂等及缺口以 [Operation Matrix](../../api/operation-idempotency-pagination-matrix.md) 与 [OD-022](../../implementation/open-decisions.md#od-022) 为准。

## 验收

覆盖主体过滤、证据权限、纠正并发、遗忘后检索重建、DSH 旧 session 失效、部分失败提示、重复操作幂等和删除回执。


## 领域规则

记忆分类、主体/有效时间、证据、冲突和检索顺序见 [Memory Domain Model](../../backend/memory-domain-model.md) 与 [Memory Extraction & Retrieval Policy](../../backend/memory-extraction-and-retrieval-policy.md)。

## 从一句聊天中提出新记忆（macOS A25）

1. 在快捷聊天选择已提交的本人消息。较早的消息可从历史页选择，也可在会话搜索里查看原文，再定位到聊天。打开 **角色记忆**，确认来源栏显示目标消息。
2. 点 **模型辅助提取…**，在原文中选中一项完整事实，点 **核对选段**。例如选中「比起美式，我现在更喜欢不加糖的拿铁。」时，应把比较对象、时间和口味一起选中。原有 **提取候选** 可离线使用。
3. 核对固定指令、实际选段、接收地址、模型、凭据来源和输出上限。首次为这一路由与角色选择累计调用数，点 **授权额度**。准备好发送时点 **确认本次提取**。每次发送都要点此按钮。**取消提取** 结束未完成的原请求，**查看原请求** 读取原回执，**停用提取** 关闭提取授权。
4. 在 **待审候选** 中并排核对原文、主体、主题、提议和时间条件。可 **接受**、**拒绝**，或 **保存编辑（仍待审）** 后再审。同题已有有效值时核对旧值，点 **更新此记忆** 才会产生新版本。
5. 在 **有效记忆** 中输入关键词，点 **查询**。希望当前角色在其他会话的文字聊天中使用它时，先为文字路由批准 A9 记忆类别，再选中准确版本，点 **文字聊天用途…**，核对接收方后点 **允许此版本用于文字聊天**。在相关聊天回合点 **查看回合记忆依据** 可核对实际用过的版本和原消息。
6. 用 **保存纠正** 写入新版本，并按需要重新确认文字聊天用途。**撤销此版本用途** 关闭该版本的模型召回。**停止使用** 会撤下本机检索、模型投影和关联依据，原始聊天按会话自身规则保留。

## 聊天后查看待审记忆（macOS A27）

打开「角色记忆 → 持续认知…」，核对标题中的角色和会话，选择「开启本机发现」。从这时起，所有获准客户端在此会话中完成的本人消息都可产生机会。机会列表显示整条原文、历史序号和处理结果。「核对所选来源」可进入原有选段提取，或核对本人报告与同回合角色回复后记录行为观察。

如需自动提取，选择「核对后台模型授权…」，查看接收方、模型、凭据、期限和累计次数，点击「授权未来新消息」。例如“工作日里，我更爱喝冰滴咖啡。”符合整句规则。模型提出的记忆出现在「待审候选」。接受或明确更新后，在「有效记忆」选中具体版本，通过「文字聊天用途…」授权跨会话召回。纠正后需核对新版本。

在「持续认知…」中可忽略机会、暂停或关闭发现，也可单独撤销模型授权。恢复后从后续新消息开始。失败或出站结果不明的请求保留原回执及已用次数。
