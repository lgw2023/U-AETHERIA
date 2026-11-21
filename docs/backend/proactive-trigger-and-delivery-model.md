# Proactive Trigger & Delivery Model

**Module:** MOD-12 · **状态：Proposed domain specification**  
**关联：** ADR-0006、ADR-0010、ADR-0017；Goal、Observation、Permission、Conversation、Delivery。

## 1. 目标

定义角色何时可以主动发起互动，以及如何选择静默、视觉动作、文字、语音或用户设定提醒。主动性服务于陪伴连续性，不以通知数量衡量。

## 2. Trigger 类型

| 类型 | 来源 | 例子 | 是否默认可主动投递 |
|---|---|---|---|
| User Schedule | 用户明确设置的时间规则 | 用户设定的休息提醒 | 按用户渠道/静默设置 |
| Shared Commitment | 双方已确认的承诺 | 约定稍后继续某话题 | 需检查有效期和用户偏好 |
| Context Change | 获准 Observation | 从 IDE 切换到会议 App | 仅生成上下文线索；通常不单独触发消息 |
| Conversation Follow-up | 用户允许的未完成话题 | 用户说“晚点提醒我继续” | 按授权期限和冷却执行 |
| Character Goal | 角色自主目标 | 角色想继续探索某个兴趣 | 先生成提议，不自动变成提醒 |
| System/Task Result | 用户授权任务的实际回执 | 工具任务完成/失败 | 去重、检查价值和隐私后再考虑表达 |

Trigger 只是“值得评估的信号”，不是投递命令。

## 3. Trigger Schema

建议包含 trigger_id、trigger_type、source_event_id、owner_id、character_id、subject_actor_id、scope_id、created_at、observed_at、due_at、expires_at、dedupe_key、permission_version、source_refs、sensitivity 和 user_intent。

必须区分用户明确请求与模型推断；不得把模型推测的“用户可能想要提醒”伪装成用户设定。

## 4. Decision 流水线

Ingest → Validate Source → Scope/Permission → Deduplicate → Expiry → DND/Busy → Sensitive Context → Cooldown/Frequency → User Value → Generate Candidate → Final Gate → Delivery → Receipt。

任一阶段可输出 suppress/defer/no-op。无价值时静默是正常决策，不必生成“我先不打扰你”的通知。

## 5. 优先级与抑制规则

建议优先级：
1. 用户当前输入、通话/会议、用户主动暂停和安全/边界限制；
2. 撤权、敏感窗口、过期候选和渠道策略；
3. DND/静默时段、冷却和频率预算；
4. 用户明确设定的提醒与共同承诺；
5. 环境变化和角色自主目标提议。

用户明确设置的提醒是否允许覆盖 DND，必须由用户单独选择；默认尊重 DND，不自行绕过。普通 context change 和角色自主目标不得覆盖 DND。

## 6. Candidate 与 Delivery 分离

生成结果先作为 ProactiveCandidate，包含 trigger refs、reason、channel proposal、expires_at、policy_version 和 content sensitivity。Core 在最终投递前重新检查权限、角色、当前回合、窗口敏感状态、DND 和候选有效期。

Delivery 至少区分：
- accepted：Core 接受投递请求；
- displayed：客户端实际显示；
- played：音频实际开始/完成播放，按回执细分；
- dismissed：用户主动关闭；
- suppressed：策略抑制；
- deferred：策略允许稍后重评；
- expired：候选过期；
- failed：渠道失败；
- unknown：无法确认实际状态。

发送到通知服务/系统通知队列不等于已显示、已读或已理解。APNs 只是未来可评估的投递例子；首版本地 Mac-host 模式不因此承诺远程推送服务。

Reminder 是用户设定的时间任务/意图类别，不是独立传输通道；实际投递仍需选择 Text、System Notification 或 Voice。现有 OpenAPI 草案 `channels` 中的 `reminder` 是待统一的 wire 命名，不能据此把任务到期记成已显示/已播放。

## 7. 打扰预算与个性化

用户可控制全局主动开关、按来源暂停、静默时段、渠道、频率偏好和语音许可。全局和每角色频率预算、冷却时长、忽略反馈权重均待用户研究/试用确定。对某次投递的关闭/忽略只调整投递偏好，不直接改变关系、人格或目标状态；用户明确拒绝/暂停目标则由独立 Goal 命令处理，仍不构成关系惩罚。

连续忽略后降低主动频率或暂停该来源；不得提高音量、升级语音或增加通知来争取回应。

## 8. 验收

相同 Trigger 重放不重复投递；过期不补发；DND/通话/输入状态抑制不合适渠道；撤权后迟到候选被丢弃；Character Goal 不直接通知；用户拒绝不扣关系；通知请求受理不记作已读；静默结果不产生空通知。
