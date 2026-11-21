# Relationship Panel

**Feature ID:** REL-001  
**状态：Proposed UI contract；维度、量表和趋势展示待用户研究验证。**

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
