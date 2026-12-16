# 待决事项与决策门槛

**整理日期：2026-11-21。** 将原有 90 条分散记录合并为 38 个有稳定 ID 的决策组，并补入本轮发现的 API 覆盖及 GROW 优先级缺口。合并只消除重复，不批准候选、不改变已确认产品方向。

**2026-11-24 补充：** 新增 OD-041 角色美术与官方原创形象，当前共 39 组。原有 90 条迁移索引保留历史范围；制作建议和文档合入不关闭已有决策。

## 使用规则

- 每个 OD-ID 是一组相互依赖的决策，不是已经完成的结论。一个组可分步关闭，须逐项记录选择、决策人、日期、依据、联动文档和剩余事项。
- 下文“牵头领域”是建议职责，不代表已任命个人。尚无被授权维护者的领域保持未指派；Founder 作最终产品/范围决定，并可授权专业评审。
- “检查点”是必须解决的触发条件，不是承诺日期；D5只制定交付计划与责任，D6按授权验证技术，真实构建/平台/发行证据在D7相应门禁取得。D6 Spike A 后已获准启动 D7 [窄范围 M0](m0-runtime.md)。
- 功能 P0/P1/P2 与决策处理顺序不同。已确认方向、字段定义、代码实现和测试通过也分别记录，见[文档协同规范](documentation-coordination.md)。
- OD 依赖表示需要联合审阅或先取得相应输入，不表示整个决策组必须等待另一组全部关闭；相互依赖项可共同评审。
- 云 Core/Relay、L3/系统音频和官方资源托管仅在范围变更提案出现时重启评审；保持现有范围不需要重新批准“不做”。

## 决策队列

| ID | 决策组 | 牵头领域（待落实人选） | 检查点 |
|---|---|---|---|
| [OD-001](#od-001) | 人格自动演化默认策略与 GROW-001 范围 | 产品/认知 | 先行：D1、D2、D4 |
| [OD-002](#od-002) | 记忆候选晋升与用户纠正 | 产品/Memory | 先行：D1、D4 |
| [OD-003](#od-003) | 关系维度、刻度与用户呈现 | 产品/Relationship/UX | 契约前：D1、D2、D4 |
| [OD-004](#od-004) | 角色情绪与衰减模型 | 产品/Emotion | 契约前：D1、D4 |
| [OD-005](#od-005) | Goal、Commitment 与现实执行的接受规则 | 产品/Goal/Policy | 先行：D1、D4 |
| [OD-006](#od-006) | Context 预算、投影与失效规则 | 认知/Conversation | 契约前：D3、D4 |
| [OD-007](#od-007) | 感知授权粒度、敏感来源与临时媒体 | 产品/Perception/隐私 | 先行：D1、D2、D4 |
| [OD-008](#od-008) | 后续感知：L3 输入活动与系统音频 | 产品/Perception | 触发后：进入首发范围前重审 |
| [OD-009](#od-009) | 主动行为频率、DND、提醒与隐私 | 产品/Proactive/UX | 先行：D1、D2、D4 |
| [OD-010](#od-010) | Avatar 通道仲裁与互动默认值 | 产品/Avatar/UX | 契约前：D2、D4 |
| [OD-011](#od-011) | 桌面 Renderer、衣装组织与 Cubism 版本 | Avatar/平台 | 验证前：D6 Spike B |
| [OD-012](#od-012) | 资产 Manifest、元数据权威与公开模型 | Asset/安全/产品 | 契约前：D4；D5制定计划；D7发行前验证 |
| [OD-013](#od-013) | 支持的 macOS/iOS 与设备窗口 | 平台/发行 | 验证前：D6；D5制定计划；D7发行前验证 |
| [OD-014](#od-014) | macOS 应用壳、Core 与原生适配栈 | 架构/平台/Core | 先行设计；验证后冻结 D3/D4 |
| [OD-015](#od-015) | iOS Live2D 与前后台资源策略 | iOS/Avatar | 验证前：D6 Spike B |
| [OD-016](#od-016) | 运行时打包、安装与自动更新 | 平台/运维 | 验证前：D6；D5制定计划；D7发行前验证 |
| [OD-017](#od-017) | APNs 与后台通知的服务依赖 | 产品/iOS/运维 | 先行范围；采用前完成 D3/D4 |
| [OD-018](#od-018) | 跨设备远程访问、云 Core 与官方 Relay | 产品/架构/安全 | 触发后：新增产品提案时 |
| [OD-019](#od-019) | 性能与体验预算 | 产品/质量/平台 | 验证后：D6；D5制定计划；D7发行前验证 |
| [OD-020](#od-020) | Swift/TypeScript SDK 与生成工具 | API/客户端 | 冻结前：D4/D6 |
| [OD-021](#od-021) | 产品操作、状态与实际 API/IPC 覆盖 | 产品/API/Core/UX | 先行：D1、D2、D4 |
| [OD-022](#od-022) | REST 幂等、并发、分页与结果访问 | API/Core/数据 | 冻结前：D4 |
| [OD-023](#od-023) | WS、Command/Event 字段与重放映射 | 协议/领域生产者/客户端 | 冻结前：D4 |
| [OD-024](#od-024) | 本机 IPC 传输与进程安全边界 | 架构/平台/安全 | 验证前：D6 Spike A |
| [OD-025](#od-025) | 唯一数据库模型与编号迁移 | 数据/Core | 冻结前：D4；验证 D6 |
| [OD-026](#od-026) | Snapshot、cursor 与离线命令资格 | Sync/iOS/Core | 冻结前：D4；验证 D6 |
| [OD-027](#od-027) | 数据保留、删除水位与恢复隔离 | 产品/隐私/数据/运维 | 先行语义；冻结 D4；D5制定保留/恢复计划；D7发行前验证 |
| [OD-028](#od-028) | 配对身份、密钥与凭据生命周期 | 安全/平台/Core | 产品选定连接方式并重新立项时 |
| [OD-029](#od-029) | 本地资料、iPhone 缓存与密钥销毁 | 产品/安全/平台 | 先行缓存范围；验证 D6 |
| [OD-030](#od-030) | 备份加密、恢复密钥与 RPO/RTO | 产品/运维/安全 | 设计 D4/D5；演练 D6 |
| [OD-031](#od-031) | 实际 Provider、路由与处理登记 | 隐私/模型路由/运维 | 配置变化时；D5制定计划；D7发行前验证 |
| [OD-032](#od-032) | DSH 工具 capability 与副作用等级 | DSH Adapter/Policy/安全 | 冻结前：D4；验证 D6 |
| [OD-033](#od-033) | 最终平台权限与发行隐私声明 | 平台/安全/发行 | 依赖锁定后；D5制定计划；D7发行前验证 |
| [OD-034](#od-034) | 诊断、审计、崩溃报告与保留 | 隐私/运维/安全 | 契约前 D4；D5制定计划；D7发行前验证 |
| [OD-035](#od-035) | 安全响应、私密渠道与维护承诺 | Founder/安全/社区/发行 | D5明确责任与流程；对外接收报告及D7发行前落实 |
| [OD-038](#od-038) | DCO 自动门禁与是否增加 CLA | Founder/社区 | D5制定规则；接受外部代码前启用门禁 |
| [OD-039](#od-039) | 文档许可 | Founder/许可治理 | 文档明确另行授权前 D5 |
| [OD-040](#od-040) | 品牌、官方资源托管与 UGC 治理 | Founder/社区/资产 | 触发后：官方托管上线前 |
| [OD-041](#od-041) | 角色美术与官方原创形象 | 产品/美术/UX | ART-W06 栖光资源交接前 |

## 决策内容与完成条件

<a id="od-001"></a>

### OD-001 人格自动演化默认策略与 GROW-001 范围

**状态：** Open：待对应决策/验证。**牵头：** 产品/认知；人选依治理授权落实。**检查点：** 先行：D1、D2、D4。

**待决定：** 成长能力方向已确认；决定 Core Persona 默认模式、字段例外、锁定和确认粒度，以及独立 GROW-001 的首发优先级。user_only 与自动提交均只是可评审模式。

**依赖/联动：** 无；定义入口：[相关规范](../product/feature-catalog.md)。关联 ADR：0004, 0010。

**M1.2：** 已验证本机暂行人工审核及测试显式选择的字段自动模式。Founder 仍需决定默认模式、字段白名单、控制粒度、验证门槛和 GROW-001 首发范围。[本机验证](m12-personality-growth.md)

**完成依据：** 对比字段级自动、需确认、user_only及锁定模式，记录默认选择与用户覆盖方式；在Feature Catalog确定GROW-001优先级，联动产品/Engine/Studio/验收，不由示例替代批准。

<a id="od-002"></a>

### OD-002 记忆候选晋升与用户纠正

**状态：** Open：待对应决策/验证。**牵头：** 产品/Memory；人选依治理授权落实。**检查点：** 先行：D1、D4。

**待决定：** 分别决定明确记住请求、普通事实、敏感信息、推断的晋升策略；不以同一阈值覆盖所有来源。

**依赖/联动：** [OD-027](#od-027)；定义入口：[相关规范](../backend/memory-extraction-and-retrieval-policy.md)。关联 ADR：0004, 0011。

**M1.0：** Core 提供角色隔离的经历来源、稳定原始记录和 Actor/Subject。发言仅形成来源凭据，未解析的主题留空。M1.1 评审明确记忆请求、一般事实、敏感信息、模型推断及 Reflection 的独立策略。[M1.0 报告](m10-identity-conversation.md)

**M1.1：** 本机提取经人工审核，显式请求作为来源属性记录。受限内容和未解析主体使用硬门槛，纠正版本优先。Founder 仍需分别决定明确记住、普通事实、敏感信息、模型推断和 Reflection 的生产晋升与拒绝策略。[实测与评测](m11-memory-pipeline.md)

**M1.2：** 成长只读取明确获准用途的当前 Fact/Summary；证据始终指向精确版本。此依赖沿用人工记忆审核，记忆晋升规则继续评审。[本机验证](m12-personality-growth.md)

**M1.3：** 关系和情绪复用人工审核且现行可用的 MemoryVersion；本轮用途授权独立记录。[实测](m13-relationship-emotion.md)

**完成依据：** 用户明确要求记住、普通事实、敏感信息和模型推断分别定义自动晋升规则；阈值不得臆定

<a id="od-003"></a>

### OD-003 关系维度、刻度与用户呈现

**状态：** Open：待对应决策/验证。**牵头：** 产品/Relationship/UX；人选依治理授权落实。**检查点：** 契约前：D1、D2、D4。

**待决定：** REL-001 为 P1 Committed direction；决定候选维度、未知状态、数值或趋势展示。OpenAPI 的 0–100 草案范围不等于量表获批。

**依赖/联动：** [OD-002](#od-002)；定义入口：[相关规范](../product/relationship-experience-policy.md)。关联 ADR：0010, 0014。

**M1.3：** 验证按对象和作用域分离的无量表建议、审核、纠正与证据去重。最终维度、刻度、界面与策略仍开放。[实测](m13-relationship-emotion.md)

**完成依据：** 决定是否保留六个候选维度、是否显示趋势/文字/数值以及何时保持未知

<a id="od-004"></a>

### OD-004 角色情绪与衰减模型

**状态：** Open：待对应决策/验证。**牵头：** 产品/Emotion；人选依治理授权落实。**检查点：** 契约前：D1、D4。

**待决定：** 决定角色自身情绪维度、基准与时间模型；不得当作对用户心理的事实判断。

**依赖/联动：** [OD-006](#od-006)；定义入口：[相关规范](../backend/emotion-and-behavior-state.md)。关联 ADR：0010。

**M1.3：** 虚拟时钟验证两种显式测试窗口及未知、低精度和过期。本机原型保留生产维度、基线和衰减为未决。[实测](m13-relationship-emotion.md)

**完成依据：** 明确角色自身情绪与用户情绪推断的主体隔离、状态维度和时间处理

<a id="od-005"></a>

### OD-005 Goal、Commitment 与现实执行的接受规则

**状态：** Open：待对应决策/验证。**牵头：** 产品/Goal/Policy；人选依治理授权落实。**检查点：** 先行：D1、D4。

**待决定：** 决定目标建议、双方约定、明确接受、完整送达及完成依据；低风险预授权自动接纳不是现行默认，拟采用时另行批准。

**依赖/联动：** [OD-009](#od-009)、[OD-032](#od-032)；定义入口：[相关规范](../backend/goal-and-commitment-domain-model.md)。关联 ADR：0010, 0017。

**完成依据：** 明确角色自主目标、用户目标、双方约定和现实 Task/Operation 的接受/完成依据

<a id="od-006"></a>

### OD-006 Context 预算、投影与失效规则

**状态：** Open：待对应决策/验证。**牵头：** 认知/Conversation；人选依治理授权落实。**检查点：** 契约前：D3、D4。

**待决定：** 决定区块优先级、裁剪和投影失效映射；锁定限制写入，不排除获准字段进入上下文。

**依赖/联动：** [OD-001](#od-001)、[OD-002](#od-002)、[OD-027](#od-027)；定义入口：[相关规范](../backend/cognitive-context-assembly.md)。关联 ADR：0004, 0016。

**M0.1：** 已以 16 回合与 8,192 估算 token 验证对话快照，记录截断与 Hash。正式 Provider tokenizer 和失效策略待评审。[实测](m01-conversation-history.md)

**M0.2：** `deepseek-official/deepseek-v4-flash` 固定词表校准记录了 ASCII JSON、桥接历史区块和估算的差异。评审项补充具体模型修订、消息模板、六类预算区块、输出预留和保守回退。运行时仍沿用 M0.1 预算。启用正式预算前需验证真实 Provider 用量和变更失效规则。[校准与待审方案](m02-context-reconciliation.md#tokenizer-校准与待审预算)

**M1.1：** 独立 Memory Projection 验证了角色、主体、权限与生命周期检查。默认 DSH 请求继续使用原历史预算，长期记忆注入、排序权重和预算优先级待评审。[投影实测](m11-memory-pipeline.md#审核检索与上下文)

**M1.2：** 本机显式启用 Persona 投影，校验版本、场景字段、权限与记忆依赖。仍使用 8,192 估算预算；正式优先级和 Provider 披露待决。[本机验证](m12-personality-growth.md)

**M1.3：** 两个独立只读投影可用本机测试开关验证。沿用 8,192 ASCII JSON 字节估算；正式发送与优先级待评审。[实测](m13-relationship-emotion.md)

**M1.4：** 仅显式合成预览执行统一编排。基线 8,192 ASCII JSON 字节、最多 16 回合，另验证紧预算。Manifest 按实际来源记录裁剪和失效。生产优先级、模型预算、Tokenizer 和接收方披露保持待决。[验证](m14-cognitive-integration.md)

**AVA-A9：** 显式启用 `approved_character_memory` 的文字路由采用独立 `live_memory_v1` 组合：必需最小身份与指令优先，其次纳入角色描述、至多五条已审核有效 `fact`/`summary` 最小正文，再按完整单元容纳同角色同会话同 `grant` 的已完成问答；不构建 Persona/Relationship/Emotion，纠正与停止使用同步失效在途流、A8 前缀与旧历史回复投影。全产品统一预算、Tokenizer 与正式披露策略仍保持 Open。[验收](../quality/avatar-a9-live-memory-acceptance.md)

**完成依据：** 明确上下文区块优先级、裁剪规则、版本失效和审计字段；不得覆盖权限/同意硬边界

<a id="od-007"></a>

### OD-007 感知授权粒度、敏感来源与临时媒体

本机验证采用四项独立授权、短期缓存和明确的窗口允许范围；采样、敏感规则及授权文案待审。 [M2.2 试验](m22-macos-perception.md)


**状态：** Open：待对应决策/验证。**牵头：** 产品/Perception/隐私；人选依治理授权落实。**检查点：** 先行：D1、D2、D4。

**待决定：** 确认 App 身份、窗口标题、空闲、单次屏幕分享的独立授权、unknown处理及临时原图/摘要留存，不把首次提示当成系统授权。

**依赖/联动：** [OD-027](#od-027)、[OD-031](#od-031)；定义入口：[相关规范](../product/perception-scenarios.md)。关联 ADR：0006, 0011, 0013。

**完成依据：** App 身份、窗口标题、空闲状态、一次性屏幕分享分别设置；不将 L1 组合授权解释为 L2；明确用户可维护的排除清单、平台无法识别时的行为和 UI 提示；区分临时原图、用户保存摘要、Memory 引用和 Provider 副本

<a id="od-008"></a>

### OD-008 后续感知：L3 输入活动与系统音频

M2.2 只验证 L1。原始输入、系统音频和后续层级维持原范围。 [M2.2 试验](m22-macos-perception.md)


**状态：** Deferred：范围提案触发后评审。**牵头：** 产品/Perception；人选依治理授权落实。**检查点：** 触发后：进入首发范围前重审。

**待决定：** L3 专指粗粒度输入活动；系统音频是独立 PER-004 候选。两者均不属于现有 P0，若推进需分别确定采样、保存、外发和平台能力。

**依赖/联动：** [OD-007](#od-007)、[OD-033](#od-033)；定义入口：[相关规范](../backend/perception-policy.md)。关联 ADR：0006, 0021, 0027。

**完成依据：** 是否需要、数据粒度、采样、保存与外发分别评审；不得记录原始按键内容；需独立 ADR、平台权限与发行渠道审查

<a id="od-009"></a>

### OD-009 主动行为频率、DND、提醒与隐私

**状态：** Open：待对应决策/验证。**牵头：** 产品/Proactive/UX；人选依治理授权落实。**检查点：** 先行：D1、D2、D4。

**待决定：** 决定观察到触发的规则、频率/冷却/预算、提醒DND例外及锁屏内容。忽略/拒绝不惩罚关系；静默无用户投递。

**依赖/联动：** [OD-005](#od-005)、[OD-007](#od-007)；定义入口：[相关规范](../product/proactive-decision-matrix.md)。关联 ADR：0006, 0010, 0011, 0017, 0027。

**完成依据：** 以用户打扰率、重复率、价值评估和用户控制为依据，不预填未经验证数字；若允许例外，需按提醒类别由用户显式选择；只降低来源频率，不影响关系/人格；具体阈值待试用；区分普通提醒、工作上下文、敏感/Intimate 内容和语音渠道；单次 App/窗口切换不直接触发主动发言；必须定义来源、价值和有效期

<a id="od-010"></a>

### OD-010 Avatar 通道仲裁与互动默认值

**状态：** Open：待对应决策/验证。**牵头：** 产品/Avatar/UX；人选依治理授权落实。**检查点：** 契约前：D2、D4。

**macOS R01 有限决定：** 栖光 C03 基础装在已确认的自动 E02 待机上可启用本机自然眨眼，默认关闭。最低优先级，一次独立等待 4–9 秒，闭合、全闭和睁开依次为 70、80、70 ms。显式表现和窗口作用域变更退休旧任务。其余形象及通道的默认值继续开放。

**待决定：** 决定表现通道抢占、人格/情绪调制、Profile数量、动作偏好、静态资源与自动换装资格；Preview不等于Active。

**依赖/联动：** [OD-001](#od-001)、[OD-004](#od-004)、[OD-012](#od-012)；定义入口：[相关规范](../specifications/avatar-presentation-coordinator.md)。关联 ADR：0005, 0010, 0018。

**完成依据：** Base Pose、Expression、Motion、Gaze、Lip Sync 的并发/恢复策略；Safety/Stop/User Action 优先级需明确；决定哪些人格字段可影响动作风格、哪些 Emotion 状态可用于表达；不得强制情绪表演或推断用户心理；首发是否只支持一个默认 Profile，还是允许桌宠/头像等多 Profile；是否允许按用户明确设置的场景偏好自动切换；需单独授权/关闭入口；默认动作频率、自动表情、注视、触摸反馈和静止模式；默认立绘比例、裁切、透明背景、fallback 资源及多平台尺寸

<a id="od-011"></a>

### OD-011 桌面 Renderer、衣装组织与 Cubism 版本

**状态：** Open：待对应决策/验证。**牵头：** Avatar/平台；人选依治理授权落实。**检查点：** 验证前：D6 Spike B。

**待决定：** 比较模型内换装、独立模型、组合资源及 PixiJS/Cubism 候选；按授权与性能结果选择版本，不提升 Voice 为P0。

**依赖/联动：** [OD-014](#od-014)、[OD-012](#od-012)；定义入口：[相关规范](../specifications/live2d-integration.md)。关联 ADR：0005, 0018, 0021。

**完成依据：** 模型内衣装、独立模型或组合资源的能力/性能/授权比较；PixiJS/Cubism 等候选、许可、版本兼容、Native/Web 平台表现

<a id="od-012"></a>

### OD-012 资产 Manifest、元数据权威与公开模型

**状态：** Open：待对应决策/验证。**牵头：** Asset/安全/产品；人选依治理授权落实。**检查点：** 契约前：D4；D5制定计划；D7发行前验证。

**待决定：** 确定manifest字段、文件/DB元数据权威、引用计数、签名信任和更新回滚；公开模型须有目标渠道分发权，本机精选包须逐件核对发行权。

**依赖/联动：** [OD-011](#od-011)、[OD-015](#od-015)、[OD-039](#od-039)、[OD-040](#od-040)；定义入口：[相关规范](../specifications/asset-pipeline.md)。关联 ADR：0005, 0018, 0025, 0027。

**完成依据：** 确定能力字段、文件哈希、依赖、许可、渠道、内容分级和签名字段；官方签名、用户本地导入、社区资源的信任等级和撤回策略；必须取得覆盖 macOS/iOS 目标发行渠道的明确授权；本机精选包独立于公开安装包；决定 DB metadata 与文件系统 manifest 的权威边界、引用计数和垃圾回收

<a id="od-013"></a>

### OD-013 支持的 macOS/iOS 与设备窗口

**状态：** Open：待对应决策/验证。**牵头：** 平台/发行；人选依治理授权落实。**检查点：** 验证前：D6；D5制定计划；D7发行前验证。

**待决定：** 决定最低OS、Apple Silicon/Intel与iPhone设备矩阵；Windows保留后续规划，不并入当前首发验收。

**依赖/联动：** [OD-011](#od-011)、[OD-014](#od-014)、[OD-015](#od-015)；定义入口：[相关规范](../platforms/capability-matrix.md)。关联 ADR：0021, 0024。

**完成依据：** 签名、感知、Live2D、打包和性能矩阵；SwiftUI、Live2D、网络和 App Review

<a id="od-014"></a>

### OD-014 macOS 应用壳、Core 与原生适配栈

**状态：** Open：待对应决策/验证。**牵头：** 架构/平台/Core；人选依治理授权落实。**检查点：** 先行设计；验证后冻结 D3/D4。

**待决定：** 比较Electron/Vue+Swift helper与SwiftUI路径；Python/FastAPI仍为Core候选。已确认Mac权威主机不等于语言/框架已冻结。

**依赖/联动：** [OD-024](#od-024)；定义入口：[相关规范](../decisions/0021-macos-ios-client-architecture.md)。关联 ADR：0021。

**M0 初验（2026-11-23）：** 暂用 Python 3.12 标准库命令行 Host 和独立 Core，真实 DSH 使用 Node.js 26。正式桌面壳和 API 框架保持待评审。[M0 初验](m0-runtime.md)

**完成依据：** 原生 API、开发成本、稳定性与 UI 复用

<a id="od-015"></a>

### OD-015 iOS Live2D 与前后台资源策略

**状态：** Open：待对应决策/验证。**牵头：** iOS/Avatar；人选依治理授权落实。**检查点：** 验证前：D6 Spike B。

**待决定：** SwiftUI客户端方向下比较Native/Metal与Web；确定前台热管理、后台停止、内存释放和恢复门槛。

**依赖/联动：** [OD-012](#od-012)、[OD-013](#od-013)；定义入口：[相关规范](../platforms/ios-client.md)。关联 ADR：0021, 0027。

**完成依据：** 授权、帧率、内存、热管理、资源复用；后台/锁屏不承诺持续动画；需确定前台热管理、内存和恢复门槛

<a id="od-016"></a>

### OD-016 运行时打包、安装与自动更新

**状态：** Open：待对应决策/验证。**牵头：** 平台/运维；人选依治理授权落实。**检查点：** 验证前：D6；D5制定计划；D7发行前验证。

**待决定：** 决定Core/DSH运行时获取、锁定依赖、更新框架、原子切换和失败回退。

**依赖/联动：** [OD-013](#od-013)、[OD-014](#od-014)、[OD-025](#od-025)、[OD-030](#od-030)；定义入口：[相关规范](../operations/deployment-overview.md)。关联 ADR：0012, 0024。

**完成依据：** 空白环境、原子升级、失败回滚

<a id="od-017"></a>

### OD-017 APNs 与后台通知的服务依赖

**状态：** Open：待对应决策/验证。**牵头：** 产品/iOS/运维；人选依治理授权落实。**检查点：** 先行范围；采用前完成 D3/D4。

**待决定：** 决定是否引入APNs及发送服务、隐私与可达性；未批准前仅描述候选，不承诺Mac离线仍可持续陪伴或可靠推送。

**依赖/联动：** [OD-018](#od-018)、[OD-031](#od-031)、[OD-033](#od-033)；定义入口：[相关规范](../operations/ios-release.md)。关联 ADR：0024。

**完成依据：** Mac 在线可达性、用户通知体验、隐私

<a id="od-018"></a>

### OD-018 跨设备远程访问、云 Core 与官方 Relay

**状态：** Deferred：范围提案触发后评审。**牵头：** 产品/架构/安全；人选依治理授权落实。**检查点：** 触发后：新增产品提案时。

**待决定：** 首版不做云Core/官方Relay，不开放公网端口；自建VPN指南也需明确支持边界，不能由APNs候选暗含Relay承诺。

**依赖/联动：** [OD-028](#od-028)、[OD-029](#od-029)、[OD-031](#od-031)；定义入口：[相关规范](../decisions/0023-device-pairing-and-local-sync.md)。关联 ADR：0020, 0023。

**完成依据：** 用户自建 VPN 支持边界另行研究；需独立 ADR、端到端加密和冲突原型

<a id="od-019"></a>

### OD-019 性能与体验预算

**状态：** Open：待对应决策/验证。**牵头：** 产品/质量/平台；人选依治理授权落实。**检查点：** 验证后：D6；D5制定计划；D7发行前验证。

**待决定：** 建立同设备/OS/模型/数据规模基线后决定门槛，不预填未经实测的启动、帧率、热管理或延迟数字。

**依赖/联动：** [OD-013](#od-013)、[OD-014](#od-014)、[OD-015](#od-015)；定义入口：[相关规范](../testing/performance-budgets.md)。关联 ADR：0005, 0019, 0021。

**完成依据：** Mac/iPhone 基线、空闲和交互负载

<a id="od-020"></a>

### OD-020 Swift/TypeScript SDK 与生成工具

**状态：** Open：待对应决策/验证。**牵头：** API/客户端；人选依治理授权落实。**检查点：** 冻结前：D4/D6。

**待决定：** 决定生成器版本、类型和枚举兼容、fixtures与CI治理；没有已生成生产SDK的事实。

**依赖/联动：** [OD-021](#od-021)、[OD-022](#od-022)、[OD-023](#od-023)；定义入口：[相关规范](../api/client-compatibility.md)。关联 ADR：0022。

**完成依据：** 类型兼容、生成质量、CI 和版本治理

<a id="od-021"></a>

### OD-021 产品操作、状态与实际 API/IPC 覆盖

**状态：** Open：待对应决策/验证。**牵头：** 产品/API/Core/UX；人选依治理授权落实。**检查点：** 先行：D1、D2、D4。

**待决定：** 补齐ID复制/归档/恢复、对话历史列表、Delete Source、权限写入、配对批准/凭据流程的传输映射；明确领域Operation/Turn与wire枚举、分阶段删除回执、Presentation并发版本、请求关联和空patch约束。当前缺口不能由文字伪造端点。聊天历史、清当前上下文、消息单删/批删及身份无法对齐的隔离归档项删除，应分别评审权限、传输映射和回执，见 [DIA-001](../product/feature-specifications/DIA-001-dialogue.md#历史与当前会话) 与 [删除传播矩阵](../database/deletion-and-propagation-matrix.md#消息单删与批量删除提案)。

**依赖/联动：** [OD-001](#od-001)、[OD-005](#od-005)、[OD-022](#od-022)、[OD-023](#od-023)；定义入口：[相关规范](../api/operation-idempotency-pagination-matrix.md)。

**M1.0：** 角色复制、归档/恢复，对话创建/继续/分页与回合控制已具备本机验证命令。公开端点、Registry 命令、设备授权、取消 Operation 及 WS 终态映射分别评审。[本机与公开接口矩阵](../api/operation-idempotency-pagination-matrix.md#7-m10-本机操作证据)

**完成依据：** 逐个P0操作标明实际HTTP或本地IPC入口/缺口，定义请求、响应、错误、版本和异步回执映射；补受理、提交、送达、部分失败、未知及清理阶段示例；配对流程需安全评审；缺失operation在批准前不得假称已存在。

<a id="od-022"></a>

### OD-022 REST 幂等、并发、分页与结果访问

**状态：** Open：待对应决策/验证。**牵头：** API/Core/数据；人选依治理授权落实。**检查点：** 冻结前：D4。

**待决定：** 确定每operation的幂等scope/TTL/结果快照、同key重放与If-Match顺序、撤权后结果访问、ETag/expected_version映射及列表稳定分页；一律expected_version不代表当前OpenAPI已声明。历史查询需明确稳定游标与过滤绑定；批量删除需确定批次限制、整组版本校验、规范化目标集合及幂等重放规则，与 [OD-021](#od-021) 的操作和回执映射同步。

**依赖/联动：** [OD-025](#od-025)、[OD-027](#od-027)、[OD-028](#od-028)；定义入口：[相关规范](../api/engineering-contract-standard.md)。关联 ADR：0003, 0022, 0023。

**完成依据：** 按各 operation 的重试窗口、外部副作用恢复和隐私要求确定 TTL、响应快照/资源引用及清理策略；为 devices/characters/memories/persona versions/experiences/relationship events/assets 定义 page size、稳定排序、filter、cursor 绑定和过期行为；同 key 重放应返回原结果；新 key 的 stale If-Match 返回 409；确定授权撤销后的结果访问规则

<a id="od-023"></a>

### OD-023 WS、Command/Event 字段与重放映射

**状态：** Open：待对应决策/验证。**牵头：** 协议/领域生产者/客户端；人选依治理授权落实。**检查点：** 冻结前：D4。

**待决定：** 审批当前 10 个命令和 27 个事件的字段、scope、retention、ordering、条件必填、hash规范化、WS序列/流控/消息上限及版本兼容；WS消息与持久域事件分别注册，不直接等同。

**依赖/联动：** [OD-021](#od-021)、[OD-024](#od-024)、[OD-025](#od-025)；定义入口：[相关规范](../protocols/README.md)。关联 ADR：0003, 0015, 0022。

**完成依据：** 断线恢复、低带宽、长对话和内存测试；按命令类别明确 expires_at、correlation_id、permission_version、policy_version、generation 和 principal；对 27 个事件逐项审批 payload、scope、sensitivity、retention、ordering、replay 和兼容窗口

<a id="od-024"></a>

### OD-024 本机 IPC 传输与进程安全边界

**状态：** Open：待对应决策/验证。**牵头：** 架构/平台/安全；人选依治理授权落实。**检查点：** 验证前：D6 Spike A。

**待决定：** 比较UDS/stdio/loopback，验证sender身份、重放与进程代次；Electron CSP/preload仅在采用该栈时细化。

**依赖/联动：** [OD-014](#od-014)；定义入口：[相关规范](../specifications/process-ipc.md)。关联 ADR：0015, 0021。

**D6 首轮（2026-11-22）：** Host 私有 stdio RPC 和 Core 所启动的 DSH SDK stdio JSON-RPC 是下一轮原型候选。已取得握手、错误代次、重放、子进程退出和最小 socket 对比证据。保留跨语言、睡眠恢复、压力、签名进程身份及重连语义评审。[验证报告](../spikes/spike-a-results.md)

**D6 第二轮（2026-11-22）：** Core→DSH 使用标准 SDK stdio 加私有 socketpair 的实验桥接，已实测增量时间链与过期取消拒绝。Host→Core 私有 stdio 继续作为候选。待验证可维护的上游接入面、背压、进程身份和长生命周期。[第二轮报告](../spikes/spike-a-round-2.md)

**M0 初验（2026-11-23）：** CLI 使用 Host 的本地 socket，Host→Core 使用私有 stdio，Core→DSH 使用 SDK stdio 和继承 socketpair。已验证三进程退出、重启和有限 IPC 队列。生产进程身份、流量门禁和正式协议保持待评审。[M0 初验](m0-runtime.md)

**完成依据：** 比较 UDS/stdio/loopback 的进程身份、认证、重放保护和跨平台维护成本；结合最终 Electron/Native 架构确定 CSP、导航限制、签名校验和窄 IPC API

<a id="od-025"></a>

### OD-025 唯一数据库模型与编号迁移

**状态：** Open：待对应决策/验证。**牵头：** 数据/Core；人选依治理授权落实。**检查点：** 冻结前：D4；验证 D6。

**待决定：** 收敛Core/relational_v2/device-sync草案和Inbox/Outbox重复模型；明确SQLite最低版本、支持升级起点、复合归属约束、隔离/回填和编号migration。M0001–M0009是计划阶段，不是已存在迁移。

**依赖/联动：** [OD-021](#od-021)、[OD-023](#od-023)、[OD-027](#od-027)；定义入口：[相关规范](../database/migration-sequence-plan.md)。关联 ADR：0003, 0008, 0014, 0021, 0023。

**M0 初验（2026-11-23）：** Core 运行骨架使用独占写锁与 SQLite `user_version=1`，覆盖 operation、队列、回合、工具与消息。该骨架独立于正式数据库迁移链。[M0 初验](m0-runtime.md)

**M0.1：** 实验库在原 SQLite 文件内升级至版本 2，保留 v1 队列及 operation/turn/tool 身份并回填历史。[迁移证据](m01-conversation-history.md)

**M1.0：** 本机运行态使用编号 `003.sql`，将 v2 原位升到 v3。角色、对话、Context 和经历来源有复合归属约束。v2 数据继续独立保留，角色分配和生产基线留待评审。[迁移与回滚](m10-identity-conversation.md#sqlite-v2--v3)

**完成依据：** owner/character/actor 负向测试、恢复演练；将 schema-draft 与 relational _v2 reference SQL 收敛为编号 migration；定义支持的升级起点和 quarantine；确认 SQLite 最低版本、WAL/FTS5/backup API 能力和支持升级来源；将 devices/installations/pairings/sessions/cursors/inbox 的多个草案代际收敛为唯一目标模型；合并 event_inbox/event_inbox_v2 字段，定义 lease、retry、conflict 和 dead-letter；明确 owner/scope、schema_version、payload_hash、correlation/causation、发布租约和保留；明确 M0001-M0009 阶段与正式 migration 编号、基线和升级兼容矩阵

<a id="od-026"></a>

### OD-026 Snapshot、cursor 与离线命令资格

**状态：** Open：待对应决策/验证。**牵头：** Sync/iOS/Core；人选依治理授权落实。**检查点：** 冻结前：D4；验证 D6。

**待决定：** 确定快照watermark/分区hash/staging/原子缓存切换、Host变化恢复、每类离线草稿或命令的资格、权限/expiry和再提交策略。pending_local不是server queued。对聊天历史、清当前上下文和消息删除分别评审 iPhone 发起范围及离线提示；未获准的删除命令不因具备本地草稿能力而自动进入重放队列。

**依赖/联动：** [OD-021](#od-021)、[OD-022](#od-022)、[OD-025](#od-025)、[OD-029](#od-029)；定义入口：[相关规范](../database/mac-iphone-sync-protocol.md)。关联 ADR：0023。

**完成依据：** 定义 snapshot_id/watermark、分区 hash、staging/atomic swap、cache generation 和失败回退；按命令副作用/授权/expiry 划分可离线草稿、可重放命令和禁止排队命令

<a id="od-027"></a>

### OD-027 数据保留、删除水位与恢复隔离

当前只持久化授权、用户规则和幂等回执；长期保留与删除仍待治理决策。 [M2.2 试验](m22-macos-perception.md)


**状态：** Open：待对应决策/验证。**牵头：** 产品/隐私/数据/运维；人选依治理授权落实。**检查点：** 先行语义；冻结 D4；D5制定保留/恢复计划；D7发行前验证。

**待决定：** 确定保留类别、tombstone单调水位、消费者回执/清理horizon与备份合并；无法获得最新删除依据时保持隔离。纠正、遗忘、删除、归档与撤权不共用一套事实状态。

**依赖/联动：** [OD-002](#od-002)、[OD-007](#od-007)、[OD-030](#od-030)；定义入口：[相关规范](../database/deletion-and-propagation-matrix.md)。关联 ADR：0008, 0011, 0020, 0023。

**M1.0：** 归档阻止新派发并保留既有历史，恢复沿用原 ID。v2 未分配历史有独立查询范围。删除水位、旧资料分配、备份合并及恢复准入规则待评审。[迁移与隔离](m10-identity-conversation.md#sqlite-v2--v3)

**M1.1：** v4 Tombstone 记录本机来源抑制及派生版本失效，保留原始对话。保留期限、物理删除、已生成 DSH 会话清理、跨设备及备份回执仍待决定。[遗忘与迁移](m11-memory-pipeline.md#sqlite-与遗忘)

**M1.2：** 人格回滚验证现行权限与 Tombstone，历史值和后续 DSH 历史投影可屏蔽失效派生。从设备、Provider 和备份清理仍需按本条验证。[本机验证](m12-personality-growth.md)

**M1.3：** Memory 版本纠正、遗忘与角色权限代次变更会写入两域的本机依赖失效账本。跨设备、水位、清理和保留待本条处理。[实测](m13-relationship-emotion.md)

**完成依据：** 定义单调水位、消费者集合、备份合并和旧副本安全清理条件；确定聊天、记忆、观察、诊断、缓存、备份和 tombstone 的保留/清理条件；决定可用权威来源、备份携带水位和恢复隔离解除条件

<a id="od-028"></a>

### OD-028 配对身份、密钥与凭据生命周期

**状态：** Open：待对应决策/验证。**牵头：** 安全/平台/Core；人选依治理授权落实。**检查点：** 产品选定连接方式并重新立项时。

**待决定：** 决定挑战证明、Mac批准、TLS身份、密钥派生、配对码、证书固定、短期凭据与轮换/撤销；不由HTTP草案猜测完整安全协议。

**依赖/联动：** [OD-021](#od-021)、[OD-024](#od-024)；定义入口：[相关规范](../security/device-pairing.md)。关联 ADR：0015, 0023。

**完成依据：** 按获批连接方式审查对端身份、设备授权、会话撤销及恢复证据。历史 IOS-13 探针见 [Spike C 归档](../spikes/spike-c-pairing-sync.md)。

<a id="od-029"></a>

### OD-029 本地资料、iPhone 缓存与密钥销毁

**状态：** Open：待对应决策/验证。**牵头：** 产品/安全/平台；人选依治理授权落实。**检查点：** 先行缓存范围；验证 D6。

**待决定：** 分别确定DB/WAL/媒体/缓存/临时文件的加密范围、Keychain生命周期、缓存内容与离线撤销窗口。Host立即拒绝访问不等于离线设备即时擦除。

**依赖/联动：** [OD-027](#od-027)、[OD-028](#od-028)；定义入口：[相关规范](../security/identity-permission-and-secret-contract.md)。关联 ADR：0011, 0015, 0023, 0024。

**完成依据：** 私密记忆最小化、撤销配对后的缓存清理；明确本地缓存密钥、Keychain 生命周期、撤销离线窗口和恢复策略；选择 Keychain-backed cache encryption、丢失设备撤销和下次连接清理方案；区分 DB、WAL、资源、iOS cache、临时媒体、诊断和备份；明确密钥轮换/销毁

<a id="od-030"></a>

### OD-030 备份加密、恢复密钥与 RPO/RTO

**状态：** Open：待对应决策/验证。**牵头：** 产品/运维/安全；人选依治理授权落实。**检查点：** 设计 D4/D5；演练 D6。

**待决定：** 私密可迁移备份需要加密；待定的是格式、算法/KDF、包装和跨设备恢复密钥，以及可接受丢失量/恢复时长、频率/保留窗口。

**依赖/联动：** [OD-025](#od-025)、[OD-027](#od-027)、[OD-029](#od-029)；定义入口：[相关规范](../operations/backup-encryption-and-recovery-policy.md)。关联 ADR：0008, 0015, 0024。

**完成依据：** Keychain、跨设备恢复、密钥丢失体验；明确备份威胁模型、密钥恢复、可接受数据丢失/恢复时长并安排演练；确定算法/KDF/密钥包装/恢复方案；Keychain 不能作为可迁移备份的唯一密钥来源；以个人数据可接受丢失量、恢复时长、磁盘成本和 tombstone horizon 为依据

<a id="od-031"></a>

### OD-031 实际 Provider、路由与处理登记

**状态：** Open：待对应决策/验证。**牵头：** 隐私/模型路由/运维；人选依治理授权落实。**检查点：** 配置变化时；D5制定计划；D7发行前验证。

**待决定：** 从实际配置登记接收方/端点/区域/数据/条款/训练用途/子处理方，确定复审责任与周期，以合成流量核对Local-only或外发声明；不虚填供应商事实。

**依赖/联动：** [OD-007](#od-007)、[OD-034](#od-034)；定义入口：[相关规范](../privacy/provider-processing-register.md)。关联 ADR：0011, 0015, 0024。

**AVA-A7 / AVA-A9：** 本机私有路由按实际 `service`、`endpoint`、`provider`、`model`、`data_categories`、额度和 `grant` 指纹绑定单次准入与客户端出站 witness；新增 `approved_character_memory` 必须重新确认授权指纹，供应商地区、留存、训练与下游处理方未核实前保持 `unknown`。总项继续保持 Open。[处理登记](../privacy/provider-processing-register.md#ava-a9-真实文字路由的角色记忆范围)

**完成依据：** 从 DSH/Core 运行配置生成；核实端点、区域、数据类别、保留、训练用途、子处理方和用户控制，不允许推测；Provider/endpoint/region/模型路由变化时重审；固定周期和责任人待确认；用合成标记核对实际 endpoint、数据类别、region 和网络外发，确认 Local-only

<a id="od-032"></a>

### OD-032 DSH 工具 capability 与副作用等级

**状态：** Open：待对应决策/验证。**牵头：** DSH Adapter/Policy/安全；人选依治理授权落实。**检查点：** 冻结前：D4；验证 D6。

**待决定：** 逐个实际工具映射capability、scope、目的、参数、DSH审批、side-effect class、幂等与Unknown恢复；不把Core数据授权当作工具执行批准。

**依赖/联动：** [OD-005](#od-005)、[OD-023](#od-023)、[OD-028](#od-028)；定义入口：[相关规范](../security/tool-and-plugin-capability-policy.md)。关联 ADR：0002, 0011, 0015。

**D6 首轮（2026-11-22）：** 在同一回合关联 DSH 的调用和结果，并在 Core 夹具验证按原 ID 查询 Unknown。标准 SDK 缺少按工具调用 ID 查询结果的接口。先验证可识别来源的持久回执，缺少回执的操作保留 Unknown。[验证报告](../spikes/spike-a-results.md)

**D6 第二轮（2026-11-22）：** 合成工具在真实 DSH 上通过三处强杀与原调用查询。持久工具回执可恢复，执行证据缺失保持 Unknown，同一 operation 不补跑。待逐工具定义可信回执、可取消性和副作用等级。[第二轮报告](../spikes/spike-a-round-2.md)

**M0 初验（2026-11-23）：** Core 先持久化原 tool call 再许可合成工具，重启冷查 DSH 原 session 的工具与 turn 终态，分别更新结果。真实工具的审批和回执规则继续按 capability 评审。[M0 初验](m0-runtime.md)

**M0.1：** 每次受控调用按 `(operation, tool_call_id)` 分别许可和对账，工具结果与副作用状态分别建模。真实工具的证明和副作用划分仍待评审。[实测](m01-conversation-history.md)

**M0.2：** 同一旧 Session 的多个 operation 和调用通过单次只读持久日志对账。真实 DSH 验证持久成功回执独立于 Unknown 回合、缺失回执保留 Unknown、索引跨页及重复查询无新增副作用。真实 capability 的可信回执和失败时副作用定义待逐项确认。[运行与基准](m02-context-reconciliation.md)

**完成依据：** 与 DSH 注册表、审批流和 Core 数据授权对齐；逐个工具确定 scope、目的、参数 schema、确认和 Unknown 恢复；将实际注册工具逐项映射到 Core capability、DSH approval、side-effect class、scope 和 idempotency

<a id="od-033"></a>

### OD-033 最终平台权限与发行隐私声明

**状态：** Open：待对应决策/验证。**牵头：** 平台/安全/发行；人选依治理授权落实。**检查点：** 依赖锁定后；D5制定计划；D7发行前验证。

**待决定：** 基于锁定依赖和实际产物核对iOS Privacy Manifest/SDK Required Reason APIs，以及macOS Hardened Runtime/entitlements/TCC用途与拒绝降级。

**依赖/联动：** [OD-013](#od-013)、[OD-014](#od-014)、[OD-015](#od-015)、[OD-017](#od-017)、[OD-031](#od-031)；定义入口：[相关规范](../operations/release-security-and-privacy-gates.md)。关联 ADR：0015, 0024, 0027。

**完成依据：** 对每个 SDK/Required Reason API 与真实网络行为逐版核对；最小 entitlement；逐项权限说明与功能一致，拒绝后可用能力明确；基于最终依赖锁文件和实际二进制逐版审核，不使用通用模板代替；对最终打包产物核对最小权限、用途文案和拒绝后的降级行为

<a id="od-034"></a>

### OD-034 诊断、审计、崩溃报告与保留

**状态：** Open：待对应决策/验证。**牵头：** 隐私/运维/安全；人选依治理授权落实。**检查点：** 契约前 D4；D5制定计划；D7发行前验证。

**待决定：** 区分最小审计元数据、运行日志、崩溃转储和用户诊断包的容量/期限/同意。默认本地诊断不意味着已启用telemetry或crash Provider。

**依赖/联动：** [OD-027](#od-027)、[OD-031](#od-031)；定义入口：[相关规范](../operations/logging-and-diagnostics.md)。关联 ADR：0011, 0015, 0024。

**完成依据：** 定义本地滚动容量、保留期、崩溃转储同意和诊断导出脱敏；是否引入 crash provider/telemetry 必须单独审批、披露和更新 Data Inventory；区分安全审计最小元数据、普通运行日志、崩溃转储和用户诊断包的期限/删除规则

<a id="od-035"></a>

### OD-035 安全响应、私密渠道与维护承诺

**状态：** Open：待对应决策/验证。**牵头：** Founder/安全/社区/发行；人选依治理授权落实。**检查点：** D5明确责任与流程；对外接收报告及D7发行前落实。

**待决定：** 指定实际收件人/事件负责人/备用维护者与通道；确定严重度、响应/披露窗口、支持版本和补丁期限。Runbook步骤不是已承诺SLA。

**依赖/联动：** [OD-033](#od-033)；定义入口：[相关规范](../operations/security-incident-runbook.md)。关联 ADR：0024–0026, 0025, 0026。

**完成依据：** 填入 SECURITY.md，明确私密报告渠道、值守人、披露协调和用户通知责任；结合维护者能力、修复复杂度和用户风险确定，不承诺未经确认的固定 SLA；Founder-led 维护模式下明确安全公告、补丁、撤回资源和维护者替补流程；Founder-led 治理需要指定安全报告收件人、不可用时的替代维护者、私密渠道和用户通知责任；确定漏洞严重度、协调披露、受影响版本支持期和安全补丁维护窗口

<a id="od-038"></a>

### OD-038 DCO 自动门禁与是否增加 CLA

**状态：** Open：待对应决策/验证。**牵头：** Founder/社区；人选依治理授权落实。**检查点：** D5制定规则；接受外部代码前启用门禁。

**待决定：** ADR-0026与CONTRIBUTING已要求DCO sign-off；待办仅为自动校验启用/门禁方式及是否额外增加CLA，不重新把DCO写成候选。

**依赖/联动：** 无；定义入口：[相关规范](../../CONTRIBUTING.md)。关联 ADR：0025, 0026。

**完成依据：** 保持DCO sign-off现行要求；为自动校验记录工具、启用证据和必需检查配置；若引入CLA，另附Founder决定及贡献流程更新。

<a id="od-039"></a>

### OD-039 文档许可

**状态：** Open：待对应决策/验证。**牵头：** Founder/许可治理；人选依治理授权落实。**检查点：** 文档明确另行授权前 D5。

**待决定：** 软件Apache-2.0已确认；文档是否另用CC BY 4.0仍待决定，不能把提议当作已生效许可。

**依赖/联动：** 无；定义入口：[相关规范](../decisions/0026-open-source-licensing-and-assets.md)。关联 ADR：0026。

**完成依据：** 是否将文档与软件分开授权

<a id="od-040"></a>

### OD-040 品牌、官方资源托管与 UGC 治理

**状态：** Deferred：范围提案触发后评审。**牵头：** Founder/社区/资产；人选依治理授权落实。**检查点：** 触发后：官方托管上线前。

**待决定：** 分别决定品牌规则、是否官方托管、版权证据、举报/下架/申诉与审核能力、响应责任和成本；客户端本地导入不隐含官方市场已存在。

**依赖/联动：** [OD-012](#od-012)、[OD-035](#od-035)、[OD-039](#od-039)；定义入口：[相关规范](../community/operations.md)。关联 ADR：0025–0027, 0027。

**完成依据：** 品牌政策、版权投诉和运营责任；举报、下架、申诉、未成年人保护；先完成权利审核、举报、申诉、下架、维护责任和存储成本模型

<a id="od-041"></a>

### OD-041 角色体系、美术方向与原创女性陪伴形象

**状态：** 产品定位已由 Founder 确认；C03 基础装的母版、表情、跨形态、R02 网页动作及独立原生样本已验收，按子项维护制作基线；分层、生产接入与发行等继续开放，本 OD 未整组关闭。**牵头：** 产品/美术/UX。**检查点：** ART-W06 首个栖光原生资源样本。

**已确认的产品决定：**

1. **蓝色大肥鱼是 U-AETHERIA 默认主角和主要桌宠**，作为 AVA-001 主线优先开发对象。
2. **栖光是 U-AETHERIA 自身的原创女性陪伴角色**，属于独立辅助形象；不属于 GPT、Claude、DeepSeek、Gemini、Kimi、Grok、Qwen、GLM 等模型角色体系，不代表任何 Provider，也不替换默认形象。
3. **模型拟人化角色是独立的第三类角色体系**，沿用各模型既有公开视觉识别与行业/社区形成的美学共识。保留已有八款设计和资源。2026-12-16 起，R 系列优先推进[Q 版形象共用能力](../art-direction/q-shared.md)。栖光与蓝色大肥鱼的现有分层样本用于回归，蓝色大肥鱼补绘与专属动作暂缓。其余七款保持原排期。
4. 角色开发优先级为：蓝色大肥鱼 P0、栖光 P1、其他七款模型拟人化角色后续阶段。不得将八模型角色全部完成设为当前主线的前置条件。
5. 栖光此前 v0.2 中性概念稿仅保留为历史记录，不作为后续女性母版的制作输入。正式造型以用户指定的[两张女性设计参考 PNG](../art-direction/official-character.md)为准；首个母版按已核验的正式识别点制作。2026-11-25 的[输入记录](../quality/qiguang-reference-intake-2026-11-25.md)已记录原件下载、摘要验证及目视结果；母版 [#61](https://github.com/lgw2023/U-AETHERIA/issues/61) 已完成，后续已验收子项见下表。

**制作基线归集（2026-11-27，核对 `main@a08f5db2fb177c8a7a6d310c14166396ab4f5702`）：** 以下事实复用各阶段已完成的美术与本机网页验收。它们提供 C03 基础装的选型对照，不重选默认主角，也不把资料归集计为新的原画实播。本轮由 [Issue #94](https://github.com/lgw2023/U-AETHERIA/issues/94) 跟踪，统一入口为[栖光 C03 选型证据与制作基线](../art-direction/qiguang-c03-selection-review.md)，逐件输入归[审阅索引](../art-direction/qiguang-c03-review-index.json)。

| 子项 | 已验收制作基线 | 依据 |
|---|---|---|
| 女性 Q 版母版与基础造型 | C03；短发基础装、现有比例与配色，原件保留为 E02/P00 | [母版报告](../quality/qiguang-master-candidate-2026-11-25.md)，#61 / PR #67 |
| 全身八表情 | E01–E08 R01；E02 为 C03 原件，E07 为第二稿 | [八表情报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md)，#69 / PR #71 |
| 正侧背与匹配半身 | 正面 C03、侧视 S04、背视 B02；八张半身按统一 `[0,0,1086,1024]` 视窗派生 | [跨形态报告](../quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md)，#73 / PR #74 |
| 六类关键姿势 | P00–P05；两档静态、五段实播与控制已通过 | [关键姿势报告](../quality/qiguang-keyposes-timing-c03-r01-2026-11-26.md)，#77 / PR #78 |
| 完整取放书网页样片 | R02；M01 第四稿与 M02 第一稿各 120 ms；28 图审阅目录、27 图完整轮，P03 可选 | [R02 报告](../quality/qiguang-book-cycle-c03-r02-2026-11-26.md)，#92 / PR #93；[R01](../quality/qiguang-book-cycle-c03-r01-2026-11-26.md)及先前书本/接触/下沿结论保留 |
| 基础装选型资料与交接输入 | 全部 51 个语义对象、50 个唯一摘要已在本机核对；正侧背、八对全身/半身、六姿势及 R02 两档归档样片对照已完成。ART-W06 可接收中性回退、表情和有限时序 | [本机对照记录](../quality/qiguang-c03-selection-2026-11-27.md)，#94 / PR #95 |

背视 B02 与书本动作 B02 是不同原图，跨阶段索引按完整文件名与摘要区分。各阶段已接受的姿态、书位和靴底差异随来源报告保留。

**当前 ART-W06：** [Issue #97](https://github.com/lgw2023/U-AETHERIA/issues/97)已实现独立AppKit样本、43路/42文件的原件准备器和原生驱动；中性首帧、双形态八表情及32段/8360ms完整轮使用共用WorkshopPlayer/PortraitView。Mac 编译、原件完整轮与双形态目视已通过，见[brief](../art-direction/qiguang-native-sample-production-brief.md)与[实际记录](../quality/qiguang-native-sample-c03-r01-2026-11-27.md)。该实现不更新默认主角或生产绑定决策。

**ART-W07 已完成：** [Issue #101 / PR #103](https://github.com/lgw2023/U-AETHERIA/pull/103)完成独立工作室的本机原画、交互与最终门禁，结果限于资源预览和两阶段应用演示，见[报告](../quality/appearance-studio-prototype-r01-2026-11-27.md)。生产 Core Binding 继续独立交接。

**当前替代衣装：** [Issue #105](https://github.com/lgw2023/U-AETHERIA/issues/105)交付 C03「书桌工作装」E02 首稿 W01 与基础装同尺度对照，已通过本机两档四背景及同台往返审阅。造型依据、参考取舍和能力差异见[brief](../art-direction/qiguang-work-outfit-production-brief.md)，实际结果见[阶段记录](../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)。本切片不关闭 ART-W04 的完整衣装制作，也不替换上述基础装已验收版本。

**工作装持书候选：** [Issue #109](https://github.com/lgw2023/U-AETHERIA/issues/109)已以 W01 与用户上传的 P04 参考副本生成 WP01 静态持书等待第一稿，重点核对托手、短袖和书脊遮挡。本次 P04 副本与历史登记原件字节不同，已保留两套身份与像素比较回执。WP01 第一稿通过本机静态原画验收。见[brief](../art-direction/qiguang-work-book-production-brief.md)与[阶段记录](../quality/qiguang-work-book-c03-r01-2026-11-27.md)。

工作装阅读 WP02 已按静态原画验收。既有八表情 ID 与运行时资源映射沿用现状。single 页面实收 34 对证据，8 次返回旧端点均为零像素差。[Issue #111](https://github.com/lgw2023/U-AETHERIA/issues/111) · [验收记录](../quality/qiguang-work-reading-c03-r01-2026-11-27.md)

**当前工作装取放过渡：** [Issue #114](https://github.com/lgw2023/U-AETHERIA/issues/114) 先制作 WP03 腰前合书静态端点，唯一编辑输入为已验收 WP01，W01 作空手对照。本机已审阅 15 张离线板及 34 对实际网页证据，8 次返回零差。[制作 brief](../art-direction/qiguang-work-book-close-production-brief.md) · [阶段记录](../quality/qiguang-work-book-close-c03-r01-2026-11-27.md)。静态开闭书对照不关闭连续合书和取放书动作子项。

**仍开放的技术/美术细节：** 工作装表情、侧背与连续持物动作、独立头像尚未完成相应制作与验收；原画分层/遮挡补绘、建模、生产资源包和绑定尚待后续交接。物理2×显示器与iPhone按各自平台专项验证，发行资格归OD-012。已验收的网页尺寸为186×248 / 372×496 CSS px，不用于推导这些平台或生产能力。基础装的比例、色板与已完成跨形态/动作继续使用上述版本；新的修改需要独立修订和实际审阅。

**依赖/联动：** [OD-010](#od-010) 管理 Profile、运行时展示与自动表现策略；[OD-011](#od-011)/[OD-015](#od-015) 管理渲染技术；[OD-012](#od-012) 管理资源与渠道；[OD-001](#od-001) 管理视觉成长涉及的人格范围。定义入口：[角色美术](../art-direction/README.md)、[栖光女性角色 brief](../art-direction/official-character.md)、[交付计划](../art-direction/delivery-plan.md)。关联 ADR：0005、0018。

**完成依据：** 蓝色大肥鱼主线按 AVA-001 既有验收推进；栖光取得带版本的女性角色设定板、Q 版/半身/衣装对照与关键动作样片，并按 ART-QA 记录实际结果；其他七款模型角色工作单独排期，不阻塞前两者。若改变默认形象，联动 ADR-0005、AVA-001、启动说明和后续实现任务；若改变运行字段或能力，另走现行契约流程。产品定位批准、美术制作、技术接入和发行验收分别记录。

## 原记录迁移索引

以下保留原事项标题到唯一 OD 的映射，便于检查没有遗漏；旧行不再独立维护状态或默认值。序号只标识整理前行次，不作为新决策 ID。

| 原序号 | 原事项 | 现决策组 |
|---|---|---|
| 01 | 最低 macOS 版本与 Intel 支持期限 | [OD-013](#od-013) |
| 02 | 最低 iOS 版本与设备矩阵 | [OD-013](#od-013) |
| 03 | Live2D iOS Native/Metal 或 Web | [OD-015](#od-015) |
| 04 | macOS Electron + Swift helper 或逐步 SwiftUI | [OD-014](#od-014) |
| 05 | OpenAPI Generator 与 Swift SDK 方案 | [OD-020](#od-020) |
| 06 | WebSocket 消息格式、流控和消息上限 | [OD-023](#od-023) |
| 07 | 配对码、证书固定、密钥轮换 | [OD-028](#od-028) |
| 08 | 跨设备远程连接 | [OD-018](#od-018) |
| 09 | iPhone 缓存内容与加密 | [OD-029](#od-029) |
| 10 | SQLite 复合外键和生产迁移 | [OD-025](#od-025) |
| 11 | Core 运行时打包与自动更新 | [OD-016](#od-016) |
| 12 | APNs 是否需要轻量通知服务 | [OD-017](#od-017) |
| 13 | 备份加密和密钥恢复 | [OD-030](#od-030) |
| 14 | 文档许可 CC BY 4.0 | [OD-039](#od-039) |
| 15 | DCO 或 CLA | [OD-038](#od-038) |
| 16 | 商标和官方资源托管 | [OD-040](#od-040) |
| 17 | 社区 UGC 资源审核机制 | [OD-040](#od-040) |
| 18 | 性能门槛 | [OD-019](#od-019) |
| 19 | 云端 Core / Relay | [OD-018](#od-018) |
| 20 | Core Persona 自动演化默认策略 | [OD-001](#od-001) |
| 21 | 记忆候选自动晋升策略 | [OD-002](#od-002) |
| 22 | 关系维度与用户可见形式 | [OD-003](#od-003) |
| 23 | Emotion 维度与衰减模型 | [OD-004](#od-004) |
| 24 | Goal 与 Shared Commitment 语义 | [OD-005](#od-005) |
| 25 | Context Snapshot 优先级与预算策略 | [OD-006](#od-006) |
| 26 | 感知观察源的默认授权粒度 | [OD-007](#od-007) |
| 27 | 敏感 App/窗口清单与 unknown 处理 | [OD-007](#od-007) |
| 28 | Observation 原始媒体与摘要保留期限 | [OD-007](#od-007) |
| 29 | L3 粗粒度输入活动统计 | [OD-008](#od-008) |
| 30 | 系统音频感知 | [OD-008](#od-008) |
| 31 | Proactive 默认频率、冷却与每日预算 | [OD-009](#od-009) |
| 32 | 用户提醒是否可覆盖 DND | [OD-009](#od-009) |
| 33 | 忽略/拒绝反馈的频率调整策略 | [OD-009](#od-009) |
| 34 | Proactive 通知与锁屏隐私默认值 | [OD-009](#od-009) |
| 35 | Observation 到 Trigger 的自动映射规则 | [OD-009](#od-009) |
| 36 | Avatar 表现通道并发与抢占优先级 | [OD-010](#od-010) |
| 37 | Persona/Emotion 到 Avatar 的表现调制范围 | [OD-010](#od-010) |
| 38 | 多套衣装的资源组织方式 | [OD-011](#od-011) |
| 39 | Avatar Presentation Profile 数量 | [OD-010](#od-010) |
| 40 | 自动换装策略 | [OD-010](#od-010) |
| 41 | Avatar 动作强度和默认互动偏好 | [OD-010](#od-010) |
| 42 | 静态立绘/头像资源规格 | [OD-010](#od-010) |
| 43 | iPhone Live2D 后台与低功耗策略 | [OD-015](#od-015) |
| 44 | Live2D Renderer 技术栈与 Cubism SDK 版本 | [OD-011](#od-011) |
| 45 | Avatar 资源 manifest JSON Schema | [OD-012](#od-012) |
| 46 | 资源包签名/信任与更新回滚 | [OD-012](#od-012) |
| 47 | 社区资源目录是否托管 | [OD-040](#od-040) |
| 48 | 公开版 Live2D 模型来源 | [OD-012](#od-012) |
| 49 | API 幂等记录保留期与结果快照 | [OD-022](#od-022) |
| 50 | 列表 API 分页参数与 cursor TTL | [OD-022](#od-022) |
| 51 | API If-Match 与 Idempotency-Key 的执行顺序 | [OD-022](#od-022) |
| 52 | IPC sender identity 与 transport | [OD-024](#od-024) |
| 53 | Command envelope 条件必填字段 | [OD-023](#od-023) |
| 54 | Event payload schema approval | [OD-023](#od-023) |
| 55 | 生产数据库 baseline 与 migration 序列 | [OD-025](#od-025) |
| 56 | iPhone 缓存加密与丢失设备清理 | [OD-029](#od-029) |
| 57 | 备份加密、RPO/RTO 和恢复目标 | [OD-030](#od-030) |
| 58 | 日志/诊断保留期限和容量上限 | [OD-034](#od-034) |
| 59 | SQLite baseline schema version 与最低运行时 | [OD-025](#od-025) |
| 60 | Core 与 device-sync schema canonicalization | [OD-025](#od-025) |
| 61 | Event Inbox 唯一物理模型 | [OD-025](#od-025) |
| 62 | Event Outbox envelope persistence | [OD-025](#od-025) |
| 63 | Tombstone watermark 与 consumer acknowledgements | [OD-027](#od-027) |
| 64 | Snapshot manifest 与 iOS cache generation | [OD-026](#od-026) |
| 65 | iPhone cache encryption/key destruction | [OD-029](#od-029) |
| 66 | Offline command eligibility | [OD-026](#od-026) |
| 67 | MediaArtifact/AssetFile 物理元数据 | [OD-012](#od-012) |
| 68 | Retention classes 与 tombstone horizon | [OD-027](#od-027) |
| 69 | Restore 时无法取得最新 tombstone 水位 | [OD-027](#od-027) |
| 70 | Production migration supported-from versions | [OD-025](#od-025) |
| 71 | Provider Processing Register 的实际接收方与数据条款 | [OD-031](#od-031) |
| 72 | DSH 工具 capability ID 与 side-effect class | [OD-032](#od-032) |
| 73 | Electron CSP/preload 与进程隔离基线 | [OD-024](#od-024) |
| 74 | macOS/iOS 本地数据加密范围 | [OD-029](#od-029) |
| 75 | 备份加密格式与跨设备恢复密钥 | [OD-030](#od-030) |
| 76 | RPO/RTO 与备份频率/保留窗口 | [OD-030](#od-030) |
| 77 | 安全响应联系人、严重度与响应时限 | [OD-035](#od-035) |
| 78 | 安全公告协调披露窗口 | [OD-035](#od-035) |
| 79 | iOS Privacy Manifest / SDK privacy manifest 实际清单 | [OD-033](#od-033) |
| 80 | macOS entitlements/TCC purpose strings | [OD-033](#od-033) |
| 81 | 诊断/崩溃报告默认策略与保留期限 | [OD-034](#od-034) |
| 82 | 社区安全报告响应能力 | [OD-035](#od-035) |
| 83 | Security incident commander 与备用响应人 | [OD-035](#od-035) |
| 84 | Security disclosure / patch response policy | [OD-035](#od-035) |
| 85 | Provider data processing register review cadence | [OD-031](#od-031) |
| 86 | 发行时 Provider 实际流量核验方式 | [OD-031](#od-031) |
| 87 | DSH Tool capability mapping | [OD-032](#od-032) |
| 88 | 安全日志与审计保留分类 | [OD-034](#od-034) |
| 89 | iOS Privacy Manifest 与第三方 SDK Required Reason API 清单 | [OD-033](#od-033) |
| 90 | macOS Hardened Runtime / Entitlements / TCC 权限清单 | [OD-033](#od-033) |

## 决策关闭记录模板

| 字段 | 必填内容 |
|---|---|
| OD-ID 与关闭范围 | 明确本次关闭的是哪些子项，未关闭部分继续 Open |
| 最终选择/未采纳候选 | 写出理由；记录仍需技术验证的假设 |
| 决策人/授权/日期 | 可核对的 Founder 或授权负责人记录 |
| 证据 | 产品评审、原型或测试报告链接；只记录实际存在证据 |
| 联动文档 | ADR、Catalog/Spec、UI、API/IPC/Event、DB、运维和验收受影响项 |
| 状态 | 决策 Approved 与技术 Validated/契约 Frozen 分开，引用[冻结矩阵](contract-freeze-and-readiness-matrix.md) |

### Spike B 对 OD-010～015 与 OD-027 的输入

OD-010 已有抢占、停止、口型取消与静态降级夹具。OD-011、OD-014、OD-015 已有官方 Native Core + Metal 和 WKWebView/PixiJS 的双端数据。OD-012 已区分私有 YUI、官方测试模型、运行时和公开源码。OD-013 的测量范围为单台 M4 Mac 与其 iPhone Simulator。OD-027 的资源卸载只覆盖本机缓存。上述决策均保持 Open。[实测与待审项](m20-live2d-renderer.md)

### M2.1 桌宠窗口的决策输入

OD-010 的交互阈值与快捷键、OD-011 的长期渲染后端、OD-014 的正式壳及显示器/Spaces 行为仍待 Founder 评审。本机 UI 偏好与按首帧提交的资源缓存分别提供 OD-012、OD-027 的实现样本。8 秒装载期限仅用于本地验证。官方模型、Cubism SDK 和 AI/Chatbot 发行许可沿用独立审核。[M2.1 窗口验收](m21-macos-pet-window.md)

## M2.3 Screen Understanding 评审输入（不关闭任何 OD）

- **OD-007**：一次性 capture scope、单窗口/显示器/裁剪模式、敏感应用与 unknown target 处理、系统 picker 与产品授权文案。
- **OD-027**：原图是否允许保存、摘要/引用保留、临时 artifact TTL、崩溃清理、备份排除与 cleanup receipt。
- **OD-031**：实际 Vision Provider、endpoint、region、model route、数据类别、保留/训练条款和子处理方。
- **OD-033**：Screen Recording/TCC、Helper 签名身份、entitlements、系统权限用途说明、拒绝/重启后的降级。
- **OD-034**：CaptureRequest 审计元数据、图像是否进入崩溃转储/诊断包、日志保留与脱敏。
- **OD-023 / OD-024**：capture/vision command 与状态 event schema、图像 payload transport、进程认证和取消/重放语义。

上述决策保持 Open。M2.3 设计稿和候选 SQL 不构成批准、技术验证或协议冻结。
