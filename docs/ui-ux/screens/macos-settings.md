# macOS Settings & Permission Center

**Feature IDs:** PER-001, PER-002, PRO-001, DEV-001, AVA-001  
**状态：Proposed UI contract；视觉稿和导航结构待 Figma 评审。**

## 1. 目的

提供 macOS Host 的系统级设置入口，集中管理感知授权、主动行为、Provider、设备配对、资源和诊断；不把不同用途权限合并成一个总开关。

## 2. 信息架构

- General：启动行为、桌宠窗口、语言、外观和无障碍。
- Perception：前台 App、窗口元数据、空闲状态、一次性屏幕理解；分别显示授权用途、状态、最近观察和暂停/撤回。
- Proactive：全局暂停、DND、忙碌状态、允许渠道、静默时段、冷却和来源偏好。
- Providers：LLM/ASR/TTS/Vision Provider、数据接收方说明、连接状态和凭据配置入口。
- Devices：已配对 iPhone、设备能力、最后同步时间、撤销和重新配对。
- Avatar & Assets：当前角色资源、资源包状态、许可/内容标签和管理入口。
- Privacy & Data：数据目录、导出、备份、诊断预览、缓存清理和删除入口。
- Advanced：日志级别、诊断状态、版本和 capability report。

## 3. 权限行交互

每项权限行展示能力用途、数据类别、处理位置/接收方、当前状态、最近变更时间，以及授权/暂停/撤回/查看最近观察入口；permission_version 放入高级诊断详情。查看说明不等于授权；OS 权限和产品用途授权分别显示。

## 4. 主动行为设置

用户可选择关闭全部主动行为、只保留视觉动作、允许文字、允许语音或用户设定提醒。语音渠道默认关闭。DND 与系统通话/输入状态的优先级需在 Proactive Policy 中定义。忽略/拒绝只影响频率偏好，不改变关系值。

## 5. 状态

Loading、Ready、Provider Unconfigured、Permission Denied、Revoked、Host Degraded、Offline Device、Pending Changes、Conflict。角色/授权/Host 业务设置保存成功须等待对应 Core 提交回执；明确属于本机 UI 的偏好按本地持久化结果反馈，不能显示为角色权威保存。

## 6. 验收

每个用途单独授权、撤回和展示接收方；L1/L2 权限明确区分；Provider 切换触发数据接收方披露；撤销配对与清理缓存分开说明；关闭主动行为后不产生新投递；Voice Provider 未配置时不显示可用语音能力。

## M2.2 本机 L1 预览

本机感知窗口逐项展示授权、系统拒绝、敏感抑制、暂停和撤权。可查看四条最近观察，添加或移除应用排除项及指定窗口允许项。查看设置不创建 grant。 [M2.2 工程记录](../../implementation/m22-macos-perception.md)

## M2.3 Screen Understanding 设置（Proposed）

Perception 页面增加 Screen Understanding 区域，分别展示：
- macOS Screen Recording/TCC 状态；
- 本次屏幕采集入口与系统权限说明；
- Vision Provider 是否已配置，以及当前接收方/区域/保留信息是否已知；
- 原图持久保存（默认关闭）、摘要保存、Memory extraction 和 Proactive use 的独立状态；
- 最近 capture request 的状态、过期和清理结果。

查看设置不形成 grant。TCC 允许、Provider 已配置或 L1 授权均不自动授权 L2 图像采集或外发。

## AVA-A14 已实现的文字服务切片

macOS 桌宠快捷聊天提供独立的“文字服务…”窗口，入口作用于当前 Host。live 模式支持非密钥草稿、离线披露接收方及数据类别、显式启停、运行时切换和操作回执恢复。凭据由启动环境提供。原生窗口展示可用性和实际 Messages 地址。操作步骤和额度语义见[桌宠使用说明](../../../spikes/avatar/pet/README.md#从快捷聊天配置当前-host-的文字服务)。

## AVA-A21 本机主动陪伴

桌宠操作菜单或应用菜单中的「主动陪伴…」打开当前角色的实验设置。首次保存启用前核对角色、会话、使用的数据和关闭入口。支持角色级开关、三个间隔、跨午夜勿扰、暂停和最近搭话原因。保存采用 Core 版本和请求键，断线可刷新核对原操作。详见[操作流程](../user-flows/proactive.md#ava-a21-本机实验)。

## AVA-A22 主动模型授权

「主动陪伴…」的内容模式可选「本机固定短句」或「模型生成短句」。按角色核对额外调用预算和可选人格字段，在确认页显式启用模型。暂停、恢复、停用和切回本机短句均沿用本窗口。文字服务的改动及凭据替换需要重新核对。[操作流程](../user-flows/proactive.md#ava-a22-模型生成短句)

## AVA-A23 本机互动状态

「主动陪伴…」内可选择情境感知期限、确认本机资料和角色、查看当前状态及到期时间，单独暂停或撤销用途。关闭情境模式后继续依照该角色原有的主动陪伴设置运行。[启用和撤销步骤](../user-flows/proactive.md#ava-a23-电脑互动状态)
