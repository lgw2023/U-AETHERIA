# Relationship Panel

**Feature ID:** REL-001  
**状态：Proposed UI contract；维度、量表和趋势展示待用户研究验证。**

## macOS 本机审核

1. 在「快捷聊天…」选择角色。两条来自不同已完成回合的 Owner 消息可以支持关系评估。例如用户亲自记录“我们一起核对了分工，也都完成了约定的任务”。一条角色共同经历，例如“我们一起完成了阅读计划”，可以支持短期情绪评估。
2. 从该角色的「记忆…」选择实际消息，提取并审核候选。已有共同经历追加了来源时，核对新来源后更新记忆版本。
3. 打开「关系与情绪…」，选择「与 Owner 的关系」或「角色自身情绪」。在已审核记忆中查看精确来源，选择关系维度，再点「允许评估所选记忆」。在「待审变化」核对原因、版本与来源，点击「接受」或「拒绝」。适用记录反映用户的陈述。角色归属和消息来源可以核查，现实事件本身由用户判断。
4. 「审核记录」可以回查处理经过。「纠正所选维度」使该维度回到未知。「停止使用当前情绪」保留审核历史，并要求后续使用更新的合格经历重新评估与确认。角色模拟情绪从来源发生时起保持 30 分钟。
5. 「启用关系措辞联动」和「启用情绪表情联动」分别控制当前角色的本机表现，初始都关闭。关闭后可继续普通聊天。用户可以随时返回同一窗口复核、更改或停用。

单会话关系及外部主体继续保存在各自范围。此窗口只使用角色私有 Owner 关系和角色自身情绪。关系标记仅描述对应的已确认经历，任何新的互动许可均需独立取得。人格和当前运行状态仍由各自入口管理。

## 目的

展示角色对特定 Actor 的关系认知、变化来源和边界，不将关系游戏化为单一好感度。

## 信息结构

- Subject Selector：当前关系主体与 scope。
- Relationship Overview：经批准的维度、趋势和更新时间。
- Change Timeline：关系事件、来源经历、理由和版本。
- Evidence Drawer：可见的来源引用与证据摘要。
- Controls：关闭自动演化、纠正错误归因、重置当前 scope、查看同意/边界设置入口。

## 交互约束

关系主体必须明确；同名 Actor 显示身份区分信息。跨角色和跨 scope 不自动聚合。尚未校准的维度不显示精确百分比；可先展示趋势/描述和证据。用户可隐藏具体维度或关闭自动关系演化。

拒绝、沉默、未回应、撤回同意不应显示为负向关系事件。成人同意和内容资格不显示为关系分数，也不能由 Relationship Panel 修改。

## 状态

Loading、No Relationship Yet、Available、Stale、Evidence Restricted、Conflict、Evolution Paused、Offline Cached。离线状态明确标记更新时间。

## API / Data

GET /characters/{id}/relationship、GET /characters/{id}/relationship/events；Relationship State 由 Core 权威写入。页面只发起用户明确的纠正/暂停意图；这类写入尚无完整公共 OpenAPI 映射，不从两个读取端点推导可写能力，见 [OD-021](../../implementation/open-decisions.md#od-021)。

## 验收

同名主体区分、scope 隔离、事件证据可追溯、关系分数不授予权限、撤回同意不扣分、未校准时不展示伪精确数字、离线状态有时间戳。


## 领域规则

关系维度、事件归因和 Consent/Permission 隔离见 [Relationship Domain Model](../../backend/relationship-domain-model.md) 与 [Relationship Experience Policy](../../product/relationship-experience-policy.md)。
