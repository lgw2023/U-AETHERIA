# 实施路线与退出条件

> D7 已验证 [M2.2 macOS Perception L1](m22-macos-perception.md) 主屏范围。[M2.3 技术验证](m23-screen-understanding-spike-2026-11-24.md)已结束，生产范围和隐私决策待定。桌宠已完成 AVA-A1 至 A4，AVA-A5 接通本机角色记忆审阅，AVA-A6 接通本机认知预览和按回合查看依据。[AVA-A7](../quality/avatar-a7-live-dialogue-acceptance.md) 已完成获准的两轮真实文字试航并合并，试航配置已停用。[AVA-A8](../quality/avatar-a8-stream-continuity-acceptance.md) 已在本机合成服务验证缓存淘汰、上下游丢片后的完整前缀恢复与持久历史交接。[AVA-A9](../quality/avatar-a9-live-memory-acceptance.md) 接通显式获准的角色记忆文字路由、独立 Memory-only 组合、在途与前缀失效及原生按回合核对，已完成获准的三轮有限试航并停用配置。产品设计与其余阶段见[产品设计与文档建设路线图](documentation-roadmap.md)。

本路线按已确认的 macOS Host + iPhone Client、App Store、Apache-2.0 和 Founder-led 约束制定。阶段时间不作为承诺；排期取决于 Spike 和平台实测。

## Gate 0：架构与开源基线

交付：ADR-0001 至 ADR-0027 状态清晰；macOS/iOS 能力矩阵；API/OpenAPI/事件契约；Owner/Character/Device/Installation 模型；Apache-2.0 LICENSE；贡献、安全、治理和资产规范。

退出条件：无未解决的 P0 边界冲突；软件许可证与第三方资产许可分离；Mac 权威写入边界明确。

## Spike A：DSH 专用运行时（macOS）

验证陪伴专用 DSH_HOME/profile、SDK 请求、流式输出、插件调用、审批、取消、进程退出和与工作 DSH 隔离。记录实际 DSH commit、profile、插件清单、工具清单和数据目录。执行见 [首轮报告](../spikes/spike-a-results.md) 与 [第二轮报告及 M0 建议](../spikes/spike-a-round-2.md)。

## Spike B：Live2D 双端

默认 DeepSeek 蓝色大肥鱼。macOS 桌宠验收六款逐帧动作和八款表情切换，Mac 与 iPhone 前台预览验收八款静态拟人形象。Hiyori 独立验证 Native/Metal 与 Web 渲染候选。记录 Cubism 授权、帧率、内存、换装、动作、口型和前后台生命周期。公开包仅使用可分发资源。

## Spike C：Mac-iPhone 配对与 API

IOS-13 局域网实测已[归档](../spikes/spike-c-pairing-sync.md)。如产品需要配对或同步，在选定实际连接方式后重新立项。

## Spike D：状态与记忆

验证稳定身份、跨会话召回、证据纠错、关系幂等、Outbox 恢复、遗忘和备份恢复。删除标记阻止旧备份复活。

## M0：工程骨架

本轮交付 macOS 命令行 Host、独立 Core、可替换 DSH Adapter、Core 本地 SQLite 和回归入口。其余工程项按各自门槛推进。[M0 初验](m0-runtime.md)

### M0.1 对话历史与重建

原地迁移 Core SQLite，在新 DSH Session 恢复近期历史，按独立调用记录工具凭据。[M0.1 实测](m01-conversation-history.md)

### M0.2 上下文预算与运行时对账

按旧 Session 批量只读索引原生终态和回执。用真实 DSH 多会话冷读基准和固定 V4-Flash Tokenizer 校准上下文成本。正式路由预算按 OD-006，实际工具副作用和审批语义按 OD-032 推进。[M0.2 实测](m02-context-reconciliation.md)

## M1：角色认知

先落实P0所需Identity、Conversation、Memory和上下文边界。Personality、Relationship、Emotion、Goal、Commitment按Catalog和OD-001/005批准的范围分批加入；模块在架构上存在不代表全部进入P0。先文字交互和模拟事件，再接真实DSH。

### M1.0 身份与对话 Core

交付本机角色生命周期、角色与对话隔离、回合控制和经历来源。v3 原地迁移保留未分配历史，真实 DSH 按角色 Context 快照重建。[M1.0 初验](m10-identity-conversation.md)

### M1.1 Memory Pipeline

已验证经历来源选择、候选、证据、人工审核、版本化记忆、关键词检索、独立投影和本机抑制。M1.2 可复用这一证据和权限边界。默认自动晋升、Context 注入与保留规则分别以 OD-002、OD-006 和 OD-027 的决议为准。[M1.1 实测](m11-memory-pipeline.md)

### M1.2 Personality & Growth Engine

本机验证角色级人格版本、有效证据驱动候选、人工审核、锁定、暂停和安全回滚。显式启用的 Persona 投影验证了真实 DSH 重建与失效；OD-001 和 OD-006 继续决定自动策略、优先级与正式发送。后续 M1.3 可从已验证的证据、权限和只读人格边界起步。[M1.2 实测](m12-personality-growth.md)

### M1.3 Relationship & Emotion Foundation

v6 支持对象和作用域隔离的关系事件、审核与纠正，以及角色自己的短期情绪和只读时间投影。macOS 真 DSH 验证试验投影、进程恢复、遗忘和停机过期。[M1.3 实测](m13-relationship-emotion.md)

### M1.4 Cognitive Integration

显式本机预览组合身份、对话、记忆、人格、关系、情绪及权限。复用 v6 快照绑定，验证 Manifest、语义 Hash、完整单元预算、跨进程重建和迟到输出失效。正式策略依对应 OD 评审。[M1.4 实测](m14-cognitive-integration.md)

## M2：macOS 桌面表现与感知

Live2D Renderer、语义动作、衣装资源管理、macOS 前台/窗口感知、权限撤回和主动行为。Voice Provider 属 VOI-001（P1 Proposed），获批后单列交付，不阻断P0文字/视觉闭环。

### M2.0 Live2D Renderer & Asset Foundation

Spike B 验证 Mac 与 iPhone 模拟器的真实渲染、generation 首帧确认、私有包生命周期及文字独立运行。M2.1 可复用表现接口验证桌宠窗口，设备窗口、许可与生产后端仍需决策。[M2.0 实测](m20-live2d-renderer.md)

### M2.1 macOS Pet Window

桌宠已验证透明窗口、快捷操作、窗口位置、真实 Core 回执、故障隔离和系统睡眠恢复。M2.2 感知工程可在此基础上启动。M2.1 第 14 项已在 186 × 248 点主屏窗口完成，Web 与 Metal 各取得两小时连续驻留证据。[运行说明](../../spikes/avatar/pet/README.md) · [证据与未决项](m21-macos-pet-window.md)

### 角色美术制作（并行设计工作）

[Art Direction](../art-direction/README.md)补齐角色造型、Q 版、表情、动作、衣装、建模及美术质量要求。当前交付为文档与原创文字 brief，样张和视觉验收仍为 Planned。按[制作计划](../art-direction/delivery-plan.md)先完成一套同角色样张，再衔接动作、衣装、模型与 Appearance Studio 视觉稿。默认 DeepSeek、八款外观和现有工程路线保持；新增形象与美术选择归 OD-041，运行策略继续归 OD-010～015。

## M3：iPhone 客户端

角色列表、文字对话、前台 Live2D、获准记忆浏览及适用的 App Store 隐私要求。跨设备配对、缓存和草稿同步待单独立项。语音、关系面板、iOS主动分享按各Feature优先级交付；APNs及发送服务按OD-017决定。

## M4：主动行为与设备同步

持久化 Scheduler、Mac 主动决策、勿扰、冷却、用户插话、按批准的交付渠道记录投递回执。AVA-A21 交付角色显式启用的本机实验切片，覆盖定时搭话、持久冷却、抑制和原生回执。通用调度任务继续按 M4 推进，跨设备同步须先确定连接方式。OD-009 保持开放。

## M5：公开发行与社区

macOS 签名/公证；iOS TestFlight/App Store；Apache 许可证与 SBOM；贡献和漏洞流程；资源包审核；备份/恢复；公开发行审计。

## 发布门禁

- macOS 干净环境安装、启动、退出、睡眠恢复和权限撤回通过。
- iOS TestFlight 核对该版实际交付的功能及权限说明。
- DSH 与工作环境隔离通过。
- 跨角色、删除、幂等、打断和工具未知状态测试通过。
- 公开资源清单与许可证核对通过。
- App Store 隐私清单、权限用途和内容策略审查完成。
- 诊断包不包含未授权内容数据。

### Avatar Workshop（本机表现）

PR #35 已合并。本机私有素材支持八个原生形象，六个形象有逐帧动作，八个均有静态表情板。发行权利继续按逐件证据审查，公开发行白名单为空。[本机回归](../quality/avatar-workshop-macos-regression-2026-11-24.md) · [权利结论](../quality/avatar-workshop-asset-rights-audit-2026-11-24.md)

AVA-A1 完成会话跟随与手动接管，A2 验证原生视觉与常驻，A3 交付快捷聊天，A4 完成快速阶段切换与回执恢复。A5 交付原生记忆提取、人工审核、来源查看、纠正和本机停止使用。A6 在显式启用的统一预览中提供按回合核对记忆版本和来源的入口。A7 交付受控文字路由与两轮试航，A8 修复流式落后与丢片恢复，A9 在显式路由授权下接入最小已审核角色记忆与按回合接收方核对。独立栖光美术继续沿原制作线程推进。[A2](../quality/avatar-a2-native-acceptance.md) · [A3](../quality/avatar-a3-quick-chat-acceptance.md) · [A4](../quality/avatar-a4-receipt-acceptance.md) · [A5](../quality/avatar-a5-memory-acceptance.md) · [A6](../quality/avatar-a6-context-preview-acceptance.md) · [A7](../quality/avatar-a7-live-dialogue-acceptance.md) · [A8](../quality/avatar-a8-stream-continuity-acceptance.md) · [A9](../quality/avatar-a9-live-memory-acceptance.md)

### M2.2 macOS Perception L1

Core 管理逐类采集授权，Host 监督 Native Helper。桌宠与设置可查看本机状态、暂停和撤权。有效授权跨睡眠、快速用户切换、未知应用抑制及主屏两小时驻留已通过实机验证。虚拟扩展屏复跑仍待补证。M2.3 的屏幕理解另行评审。[实现与验证](m22-macos-perception.md)

### M2.3 Screen Understanding（设计与授权评审）

PR #34 已合并单次屏幕理解的设计基线。技术验证已结束，分项证据与未验证的系统交互记录在 Spike 报告中。#40 已关闭，#41 保留历史 Draft。生产实现仍待用途授权、Founder 与隐私决策。单窗口单帧为首期候选，显示器模式须先验证敏感应用排除。OD-007、OD-027、OD-031、OD-033、OD-034 保持 Open。[M2.3 设计评审](m23-screen-understanding-design.md) · [Spike A–D 证据与未决项](m23-screen-understanding-spike-2026-11-24.md)

### M2.4 Avatar / Perception Presentation Integration（候选）

在 M2.3 屏幕理解与 M2.2 L1 的权限、scope 和数据生命周期稳定后，再评审如何把获准的 Observation 摘要映射到角色表现意图。不得直接把截图、窗口标题或未经授权的推断交给 Avatar；角色动作/表情与 Core 语义状态、用户偏好和当前 turn generation 仍需独立仲裁。

### AVA-A10 原生角色创建与基本资料编辑

本机快捷聊天现已接入 ID-001 的角色创建、三字段编辑、资料版本竞争与请求恢复。后续阶段继续跟踪 Persona 编辑与成长建议、角色生命周期管理、外观选择和 Provider 配置。[本机交付与复现](../quality/avatar-a10-character-editor-acceptance.md)

### AVA-A11 原生人格管理与成长建议审核

macOS 桌宠接入 M1.2 人工流程。快捷聊天的角色选择框确定目标，A5 已接受的精确记忆版本可经单独许可用于成长评估。A6 本机模式用于逐回合核对人格进入实际请求的情况。GROW-001 的产品优先级、OD-001 的自动默认策略以及公共契约冻结分别按原决策流程跟踪。[专项验收](../quality/avatar-a11-persona-review-acceptance.md)

### AVA-A12 真实文字路由使用获准角色人格

Mac Core 和 AppKit 按独立 grant 接入已提交的人格字段及所选回合依据。已完成三轮获准的隔离真实试航，逐轮核对手动编辑和成长来源停用后的实际出站字段，配置已停用，额度已用完。OD-001 的自动默认策略、GROW-001 的产品优先级及公共契约冻结继续按现有决策跟踪。[本机验收与有限试航](../quality/avatar-a12-live-persona-acceptance.md)

### AVA-A13 原生角色生命周期

已验收 Mac AppKit 角色分页、复制基础资料、归档和恢复。Core 持久保存带版本的操作回执，角色归档撤销其排队和在途任务，恢复沿用原角色 ID。[本机验收](../quality/avatar-a13-character-lifecycle-acceptance.md)

### AVA-A14 当前 Host 的文字服务

已验收本机设置窗口、接收方与披露范围核对、启用、停用、额度和请求恢复。A7、A9、A12 的实际试航配置继续停用。[本机验收](../quality/avatar-a14-service-settings-acceptance.md)

### AVA-A15 原生会话管理

Mac Core 与 AppKit 已接入按页浏览、可靠新建、本机标题、只读历史、归档、恢复及显式绑定。本机原生短测和连续可见常驻已完成。交付证据与最终门禁见 [A15 本机报告](../quality/avatar-a15-conversation-manager-acceptance.md)。

### AVA-A16 本机应用启动与首次使用

当前 Mac 的开发安装支持一次构建、Finder 重开、连接外部 Host、启动自有 live Host 与恢复资料。从启动页进入既有角色、文字服务及会话管理。[运行与准备说明](../operations/macos-installation.md) · [A16 本机验收](../quality/avatar-a16-local-launcher-acceptance.md)

### AVA-A17 本机文字服务凭据

A17 已安装至本机日常应用。受验 head 为 `572dc92c7e950c8cb2aa80eeda0afa375b6892ba`，安装包构建自 `1d1be7da975919b1791f0e6e0681c4fbe1adb60d`，CDHash 为 `8185bf70dc7eb070fad7a2a42cf28e88e339d8ff`。启动页可管理当前资料的服务凭据，跨签名更新时显示授权与恢复入口。[A17 发布记录](https://github.com/lgw2023/U-AETHERIA/issues/164#issuecomment-7271316497)

### AVA-A18 主快捷聊天长历史

新绑定与重开从最近页进入，用户按需向前或向后浏览。实时控制跟随 Core 当前回合，旧回合仍可打开依据或提取记忆。原发送结果单独按 operation 恢复。[本机操作](../ui-ux/screens/macos-chat.md#ava-a18-长会话阅读) · [A18 本机验收](../quality/avatar-a18-history-window-acceptance.md)

### AVA-A19 角色内关键词搜索

Mac 会话管理提供含已归档历史的文字搜索、独立原文窗口和显式聊天定位。私有 IPC 协商只读能力，A18 继续负责聊天窗口分页；原文使用既有回合依据与记忆来源规则。日期筛选、跨角色与语义搜索、消息删除、清上下文和主动搭话另行推进。[Mac 操作](../ui-ux/screens/macos-chat.md#ava-a19-搜索历史) · [本机记录](../quality/avatar-a19-history-search-acceptance.md)

### AVA-A20 本机上下文重置

A20 已合并并安装到本机日常应用。受验 head 为 `8525da99de0777f5ad9f39fef0c393f2408ed9b6`，merge 为 `6b5a85535797109af15d44765c9283f69f6cf93b`，实际安装 build 为 `d1ec680dc4ef5f1f101526bc93f03425b2cbf5d9`，CDHash 为 `8a22894608dde535a216f05f02ac5308a51e2dfe`。连续可见常驻 1803.038 秒。[A20 验收](../quality/avatar-a20-context-reset-acceptance.md)

### AVA-A21 本机主动陪伴

macOS 桌宠提供按角色启用的实验设置、到期搭话、勿扰及暂停。Core 保存独立事件账本与原生回执，以会话、权限和当前上下文代次约束投递。[操作](../ui-ux/user-flows/proactive.md#ava-a21-本机实验) · [验收](../quality/avatar-a21-proactive-companion-acceptance.md)

### AVA-A22 模型生成主动陪伴

Mac 本机实验沿用 A21 的到期机会和原生显示租约。角色可独立授权 A14 接收方生成有限次短句。Core 将准入、实际出站、生成结果及展示回执关联至同一事件；普通聊天优先。OD-009、OD-006、OD-031 继续开放。[使用流程](../ui-ux/user-flows/proactive.md#ava-a22-模型生成短句) · [专项记录](../quality/avatar-a22-proactive-generation-acceptance.md)

### AVA-A23 本机空闲与恢复互动

当前 macOS 桌宠增加按角色授权的情境模式。Host 监督包内预编译的受限 Helper，Core 使用短期空闲状态，在原有机会、冷却及用户优先级内决定是否搭话。角色用途许可独立于本机感知采集和 A22 模型授权。OD-007、009、027、031、033、034 保持开放。[专项验收](../quality/avatar-a23-contextual-companion-acceptance.md)

## AVA-A24 本机审核与表现

在明确的角色选择下，已审核的精确 MemoryVersion 经显式评估和人工确认，分别形成角色私有 Owner 关系或角色自身限时情绪。两个独立用途开关控制原有主动陪伴机会的本机措辞和静态表情。操作步骤见[关系与情绪窗口](../ui-ux/screens/relationship-panel.md)。OD-003、OD-004、OD-006、OD-009 及 REL-001 原 P1 范围继续保留。

## AVA-A25 模型辅助长期记忆

macOS 角色记忆窗口支持从已提交的本人消息中选段、核对实际出站、按次确认、对照原文审核，再为准确版本确认跨会话文字聊天用途。v19 复用原候选、证据和版本体系，增加独立提取结算与版本用途回执。首期使用六个本机登记主题和关键词检索。真实服务的语言理解质量与隐私条款待独立试航。OD-001、OD-002、OD-006、OD-027、OD-031 保持开放。[操作](../ui-ux/screens/memory-center.md#从一句聊天中提出新记忆macos-a25) · [专项验收](../quality/avatar-a25-assisted-memory-acceptance.md)

## AVA-A26 角色行为观察与模型辅助人格成长

A5 保存 Owner 报告的已发生行为及原文。A26 在 A11 人格窗口对表达风格、互动偏好提供逐次确认的多证据反思，建议经人工审核形成版本。普通聊天使用派生字段需要另行确认。OD-001、002、006、027、031 继续开放。

## AVA-A27 持续认知

macOS 在明确开启的角色和会话内发现新完成的本人消息，独立授权后可自动生成 A5 待审记忆。已审核的角色行为观察可预填 A26 的表达风格与互动偏好评估。schema 21 登记作用域、机会、授权、后台尝试及成长材料处理结果。公共 API、iOS 产品范围与 GROW-001 沿用既有约定。OD-001、002、006、027、031 继续开放。 [A27 专项验收](../quality/avatar-a27-continuous-cognition-acceptance.md)

## AVA-A35 从已审核记忆接续话题

[本机一次续聊](../ui-ux/user-flows/proactive.md#ava-a35-从记忆安排一次本机续聊)将用户明确选中的有效记忆版本接入现有主动搭话机会。SQLite v23 为每个会话增加独立用途记录，随原有机会账本原子登记一次投递。v22 资料升级后须经明确确认才会产生计划。旧程序只能读取升级前备份的 SQLite 资料。用户反馈调频、自动选题及跨设备投递仍由既有 [OD-009](open-decisions.md#od-009) 跟踪。

## AVA-A36 搭话节奏适应

[按明确关闭反馈放慢搭话](../ui-ux/user-flows/proactive.md#ava-a36-根据明确反馈放慢搭话)复用已有原生气泡及 Core 事件回执，按角色显式启用，使用同一设置版本的实际展示结果决定有界的下一次冷却。不追加模型调用或关系、人格推断。v24 新字段默认关闭，自动记忆选题仍待独立用途设计。候选验收及发版以对应 PR 回执为准。

A36 已从实际 merge `75d043e6632e08d832f908a5461c3c738debd64b` 安装并通过日常路径冒烟，见 [PR #254](https://github.com/lgw2023/U-AETHERIA/pull/254)。A36.1 仅补齐保留冷却的可见性与原生回归，schema 保持 24；候选与实际安装以 [#257](https://github.com/lgw2023/U-AETHERIA/issues/257) 的回执为准。

## AVA-A37 原生配置云端记忆发现

Mac 自有连接的「记忆发现服务…」可离线核对现有百炼或 OpenAI 接收方，管理独立钥匙串凭据并明确重连。完整消息出站沿用角色记忆中的独立授权。旧环境配置继续兼容，受管配置按资料、Owner、目标和代次核对。[配置与用途边界](../quality/avatar-a32-local-memory.md#mac-原生配置a37) · [验收工单](https://github.com/lgw2023/U-AETHERIA/issues/260)
