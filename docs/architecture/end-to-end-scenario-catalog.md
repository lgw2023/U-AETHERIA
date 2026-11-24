# End-to-End Scenario Catalog

**状态：Proposed product/architecture acceptance baseline。**  
每个场景描述用户可观察的完整结果；具体 API/事件字段以契约冻结版本为准。

## E2E-01 首次相遇：创建并呈现角色

**目标：** 用户不配置所有可选能力，也能完成角色创建并理解当前可用能力。

前置：macOS Host 安装完成；无角色数据。

主流程：
1. Host 展示本地数据归属和 Mac/iPhone 关系。
2. 用户创建 Character，设置名称、语言、初始 Persona 和边界。
3. 首次显示 DeepSeek 蓝色大肥鱼。用户可选择其他拟人形象，资源缺失时显示对应角色名与缺图提示。
4. Identity Core 创建稳定 character_id。
5. Asset Manager 验证资源许可、文件完整性和平台兼容。
6. Renderer 加载资源并返回当前 generation 首帧 receipt；失败不回滚角色创建。
7. DSH/Provider 配置可以跳过；未配置时显示 setup required，不伪装可聊天。
8. Perception、Notification、Voice 等用途分别询问，允许拒绝/稍后。
9. 用户进入桌宠和 Chat；可用能力以 Capability Projection 展示。

结果：Character Active；权限状态独立；Avatar ready/degraded；DSH configured/unconfigured。角色身份创建成功不依赖资源/模型成功。

异常：资源无许可、模型加载失败、Provider 未配置、权限拒绝、Core 磁盘错误。各异常不得造成半个角色被错误显示为完整创建成功。

验收：ID-01..03、UI-01、AV-02、AV-16、COG-02。

## E2E-02 日常陪伴：自由对话到视觉表达

**目标：** 同一角色在无固定剧情的情况下持续对话，并按语义/状态选择适当表现。

主流程：
1. 用户从 Pet Window 或 Chat 输入。
2. API 验证 Owner/Character/Pairing/权限和幂等身份。
3. Conversation 创建 turn；Context Orchestrator 组装当前版本化上下文。
4. DSH 生成文本/工具候选。
5. Core 校验结果并提交 assistant message。
6. UI 展示文本；Presentation Coordinator 决定是否动作/表情。
7. 只有 Voice 已启用且播放真实开始时，Renderer 才接收 lip-sync cues。
8. Renderer/Delivery 返回真实回执。
9. Memory Pipeline 可生成记忆候选；没有长期价值时 no-op。

关键不变量：文字提交不依赖 Avatar/Voice 成功；表现失败不重做 turn；DSH 输出不直接成为事实记忆。

异常：DSH 超时、网络断开、工具 Unknown、Renderer 崩溃、资源不支持动作、Voice 未启用。

验收：DIA-01..04、API-01..04、AV-02、AV-08、AV-15、COG-17。

## E2E-03 长期成长：共同经历到人格/关系变化

**目标：** 角色逐步形成可追溯的记忆、人格、关系和目标，但不是每次互动都强制成长。

主流程：
1. Conversation 已提交互动，或 Perception 提交授权 Observation。
2. Core 创建 Experience，区分 actor 与 subject_actor。
3. Memory Pipeline 产生候选并校验来源、时间、scope、冲突、敏感度和用户纠正。
4. Memory Core 提交 MemoryItem 或 no-op。
5. Reflection 可分别提出 Persona、Relationship、Goal 候选；Emotion 更新短期状态。
6. 各领域独立校验 base version、lock、permission 和 evidence。
7. 获准变化形成各自版本/事件；未获准候选保持 pending/rejected/stale。
8. Context Orchestrator 在下一回合构建新投影。
9. Persona/Behavior/Dialogue Intent 可影响后续表现风格，但不强制动作。

结果：每种变化可单独追溯；不存在“一个模型输出同时写五张表”。

异常：同名主体、时间冲突、用户纠正、用户锁定人格字段、权限撤回、候选基于旧版本。

验收：COG-01..18、GROW-01..10、MEM-01..04。

## E2E-04 环境感知到主动搭话

**目标：** 角色在适当时机主动表达，也能判断静默。

主流程：
1. Perception Provider 按当前授权采集 L1 元数据或用户指定的 L2 内容。
2. Core 再验证 permission_version、scope、sensitivity 和 expires_at。
3. Observation 被保存为允许的最小记录；仅在适用时产生 Trigger。
4. Proactive Engine 校验来源、去重、有效期、DND、Busy、敏感上下文、冷却、渠道和用户价值。
5. 无价值或时机不合适时 no-op/suppress/defer。
6. 需要生成时 DSH 仅产生候选。
7. Delivery Final Gate 再次验证权限、策略、角色状态和候选有效期。
8. 按用户偏好选择 Visual/Text/Voice；语音需独立启用。
9. 客户端返回 displayed/played/dismissed 等实际回执。

关键不变量：Observation ≠ Memory；Trigger ≠ Delivery；accepted ≠ displayed；displayed ≠ read。用户忽略/拒绝不扣关系。

验收：OBS-01..07、PRO-01..13、SCH-01..03。

## E2E-05 记忆纠正与遗忘跨设备传播

**目标：** 用户在 Mac 或配对 iPhone 发起纠正/遗忘后，所有新上下文不再使用失效记忆。

主流程：
1. UI 展示 Memory、来源和影响范围。
2. 用户 Correct 或 Forget；领域命令需要并发前置条件和幂等身份。当前 PATCH memory 使用 If-Match，POST forget 尚缺版本前置条件，不把目标要求当作现有字段。
3. Core 事务提交新版本或 tombstone，并创建 operation/outbox。
4. Retrieval/summary/derived index 失效；Context Orchestrator 标记相关 snapshot/session 过期。
5. Sync 向已配对客户端传播新版本/tombstone。
6. 客户端事务应用事件和 cursor 一并提交。
7. 每个消费者返回清理/应用 receipt。
8. Operation 仅在要求的清理范围有足够回执时标记完成；部分失败展示清理中/部分失败。当前 HTTP Operation 尚缺对应分阶段字段，不将这些 UI/领域词直接作为已有 status 枚举。

关键不变量：旧备份/缓存/DSH session 不得复活被遗忘内容；不把一个服务的完成回执冒充所有设备清理完成。

验收：MEM-02/03、REL-02、DEV-01/02、COG-06。

## E2E-06 角色换装与表现恢复

**目标：** 用户更换外观不破坏角色认知状态。

主流程：Select → Preview → Validate Rights/Compatibility → Stage → Renderer Load → First Frame Receipt → Commit Active Binding → Sync Projection。

异常：manifest/hash 错误、缺少动作、资源许可不适用、快速连续换装、Renderer 崩溃、iPhone 离线、资源卸载仍被引用。

关键不变量：Preview 不提交；只有最新 generation 可提交；失败保留旧 binding；离线只 pending_local。

验收：AV-01..29、PKG-01..04。

## E2E-07 Mac/iPhone 配对、离线和恢复

**目标：** iPhone 访问同一角色，同时不成为第二权威 Core。

主流程：Mac Challenge → iPhone Redeem → Mac Approval → Pairing Active → Snapshot → Incremental Events → Offline Draft → Reconnect。未发送草稿继续保留；用户已明确提交且获准离线排队的命令再进入 Version/Permission Check → Apply/Conflict Resolution。

关键不变量：Pairing 不等于任意权限；客户端声明能力不等于授权；cache transaction 与 cursor commit 原子化；撤销后 Host 立即拒绝新请求。

验收：DEV-01/02、DB-05/06、UI-02、SCH-01。

## E2E-08 权限撤回与迟到结果

**目标：** 用户撤回授权后，所有相关异步流程停止使用旧授权。

主流程：Revoke → permission_version increment → Stop Provider/Queue → Invalidate Context → Cancel Candidate/Delivery → Reject Late Result → Cleanup → Receipts.

关键不变量：每个异步边界重新验证版本；已提交历史数据的保留/遗忘/删除按用户选择处理；不能承诺已发送给第三方 Provider 的数据可以从对方系统强制删除。

验收：PRC-01、PER-03/04、COG-16、ADL-03。

## E2E-09 多模块部分故障下的降级陪伴

**目标：** 单个可选模块故障不让整个陪伴产品不可用。

降级原则：
- DSH unavailable：保留草稿、显示后端不可用，不伪造回复。
- Memory unavailable：允许手动对话，明确当前无法检索/提交记忆。
- Perception unavailable/denied：关闭观察，手动聊天继续。
- Avatar unavailable：静态立绘/头像或中性占位。
- Voice unavailable：文字继续，不伪造播放。
- Sync unavailable：显示 Host Offline、last_synced_at 和 pending_local。
- Asset Manager unavailable：使用已验证缓存资源，不激活未知资源。
- Delivery unavailable：保留决策状态并按 expiry 对账，不无限补发。

验收：OPS-01、UI-01/02、AV-02/15、API-01/04。
