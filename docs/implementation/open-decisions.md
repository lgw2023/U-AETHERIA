# 待决事项与决策门槛

已确认的产品选择不在本表重复作为待决事项。以下项目需通过 Spike、实机测试或单独评审确定。

| 事项 | 当前状态 | 决策依据/门槛 | 关联 ADR |
|---|---|---|---|
| 最低 macOS 版本与 Intel 支持期限 | 待实机验证 | 签名、感知、Live2D、打包和性能矩阵 | 0021, 0024 |
| 最低 iOS 版本与设备矩阵 | 待实机验证 | SwiftUI、Live2D、网络和 App Review | 0021, 0024 |
| Live2D iOS Native/Metal 或 Web | 待验证 | 授权、帧率、内存、热管理、资源复用 | 0021, 0027 |
| macOS Electron + Swift helper 或逐步 SwiftUI | 待验证 | 原生 API、开发成本、稳定性与 UI 复用 | 0021 |
| OpenAPI Generator 与 Swift SDK 方案 | 待验证 | 类型兼容、生成质量、CI 和版本治理 | 0022 |
| WebSocket 消息格式、流控和消息上限 | 待验证 | 断线恢复、低带宽、长对话和内存测试 | 0022 |
| 配对码、证书固定、密钥轮换 | 待安全 Spike | 威胁模型、局域网攻击和设备撤销测试 | 0015, 0023 |
| 局域网外连接 | 首版不做官方 Relay | 用户自建 VPN 支持边界另行研究 | 0023 |
| iPhone 缓存内容与加密 | 待产品/安全确认 | 私密记忆最小化、撤销配对后的缓存清理 | 0011, 0023 |
| SQLite 复合外键和生产迁移 | 待 Spike | owner/character/actor 负向测试、恢复演练 | 0003, 0014, 0023 |
| Core 运行时打包与自动更新 | 待验证 | 空白环境、原子升级、失败回滚 | 0012, 0024 |
| APNs 是否需要轻量通知服务 | 待验证 | Mac 在线可达性、用户通知体验、隐私 | 0024 |
| 备份加密和密钥恢复 | 待验证 | Keychain、跨设备恢复、密钥丢失体验 | 0015, 0024 |
| 文档许可 CC BY 4.0 | 待决定 | 是否将文档与软件分开授权 | 0026 |
| DCO 或 CLA | DCO 候选，待启用 | 贡献者权利声明与维护成本 | 0025, 0026 |
| 商标和官方资源托管 | 待决定 | 品牌政策、版权投诉和运营责任 | 0025–0027 |
| 社区 UGC 资源审核机制 | 托管服务前必须决定 | 举报、下架、申诉、未成年人保护 | 0027 |
| 性能门槛 | 待实测 | Mac/iPhone 基线、空闲和交互负载 | 0005, 0019, 0021 |
| 云端 Core / Relay | 首版明确不做 | 需独立 ADR、端到端加密和冲突原型 | 0020, 0023 |
| Core Persona 自动演化默认策略 | 待 Founder 决策；现有文档存在差异 | ADR-0010 确认核心人设可随经历自动演化；Personality Engine 提议 Core Persona 默认 user_only。需明确默认模式、字段例外和用户控制粒度 | 0004, 0010 |
| 记忆候选自动晋升策略 | 待产品评审/评测基线 | 用户明确要求记住、普通事实、敏感信息和模型推断分别定义自动晋升规则；阈值不得臆定 | 0004, 0011 |
| 关系维度与用户可见形式 | Proposed | 决定是否保留六个候选维度、是否显示趋势/文字/数值以及何时保持未知 | 0010, 0014 |
| Emotion 维度与衰减模型 | Proposed | 明确角色自身情绪与用户情绪推断的主体隔离、状态维度和时间处理 | 0010 |
| Goal 与 Shared Commitment 语义 | Proposed | 明确角色自主目标、用户目标、双方约定和现实 Task/Operation 的接受/完成依据 | 0010, 0017 |
| Context Snapshot 优先级与预算策略 | Proposed | 明确上下文区块优先级、裁剪规则、版本失效和审计字段；不得覆盖权限/同意硬边界 | 0004, 0016 |

| 感知观察源的默认授权粒度 | 待产品/隐私评审 | App 身份、窗口标题、空闲状态、一次性屏幕分享分别设置；不将 L1 组合授权解释为 L2 | 0006, 0011, 0013 |
| 敏感 App/窗口清单与 unknown 处理 | Proposed：unknown 默认不采集屏幕内容 | 明确用户可维护的排除清单、平台无法识别时的行为和 UI 提示 | 0006, 0011 |
| Observation 原始媒体与摘要保留期限 | 待决定 | 区分临时原图、用户保存摘要、Memory 引用和 Provider 副本 | 0006, 0011 |
| L3 粗粒度输入活动统计 | 首版默认关闭/不纳入 P0 | 是否需要、数据粒度、采样、保存与外发分别评审；不得记录原始按键内容 | 0006 |
| 系统音频感知 | 首版不默认支持 | 需独立 ADR、平台权限与发行渠道审查 | 0006, 0021, 0027 |
| Proactive 默认频率、冷却与每日预算 | 待用户研究 | 以用户打扰率、重复率、价值评估和用户控制为依据，不预填未经验证数字 | 0006, 0017 |
| 用户提醒是否可覆盖 DND | Proposed：默认不覆盖 | 若允许例外，需按提醒类别由用户显式选择 | 0006, 0017 |
| 忽略/拒绝反馈的频率调整策略 | Proposed | 只降低来源频率，不影响关系/人格；具体阈值待试用 | 0006, 0010 |
| Proactive 通知与锁屏隐私默认值 | 待产品/隐私评审 | 区分普通提醒、工作上下文、敏感/Intimate 内容和语音渠道 | 0011, 0027 |
| Observation 到 Trigger 的自动映射规则 | Proposed | 单次 App/窗口切换不直接触发主动发言；必须定义来源、价值和有效期 | 0006, 0017 |

| Avatar 表现通道并发与抢占优先级 | Proposed，待模型/Renderer 评审 | Base Pose、Expression、Motion、Gaze、Lip Sync 的并发/恢复策略；Safety/Stop/User Action 优先级需明确 | 0005, 0018 |
| Persona/Emotion 到 Avatar 的表现调制范围 | Proposed | 决定哪些人格字段可影响动作风格、哪些 Emotion 状态可用于表达；不得强制情绪表演或推断用户心理 | 0010, 0005 |
| 多套衣装的资源组织方式 | 待 Spike B | 模型内衣装、独立模型或组合资源的能力/性能/授权比较 | 0005, 0018, 0021 |
| Avatar Presentation Profile 数量 | TBD | 首发是否只支持一个默认 Profile，还是允许桌宠/头像等多 Profile | 0005, 0018 |
| 自动换装策略 | 首版不默认自动换装 | 是否允许按用户明确设置的场景偏好自动切换；需单独授权/关闭入口 | 0005, 0018 |
| Avatar 动作强度和默认互动偏好 | 待 UI/用户研究 | 默认动作频率、自动表情、注视、触摸反馈和静止模式 | 0005 |
| 静态立绘/头像资源规格 | Proposed | 默认立绘比例、裁切、透明背景、fallback 资源及多平台尺寸 | 0005, 0018 |
| iPhone Live2D 后台与低功耗策略 | 平台边界已明确，具体策略待验证 | 后台/锁屏不承诺持续动画；需确定前台热管理、内存和恢复门槛 | 0021 |
| Live2D Renderer 技术栈与 Cubism SDK 版本 | 待 Spike B | PixiJS/Cubism 等候选、许可、版本兼容、Native/Web 平台表现 | 0005, 0018, 0021 |
| Avatar 资源 manifest JSON Schema | Proposed | 确定能力字段、文件哈希、依赖、许可、渠道、内容分级和签名字段 | 0018, 0027 |
| 资源包签名/信任与更新回滚 | 待安全/资源 Spike | 官方签名、用户本地导入、社区资源的信任等级和撤回策略 | 0018, 0025, 0027 |
| 社区资源目录是否托管 | Deferred decision | 先完成权利审核、举报、申诉、下架、维护责任和存储成本模型 | 0025–0027 |
| 公开版 Live2D 模型来源 | 待决定 | 必须取得覆盖 macOS/iOS 目标发行渠道的明确授权；本机 YUI 资源不作为默认公开资源 | 0005, 0018, 0027 |

| API 幂等记录保留期与结果快照 | Proposed | 按各 operation 的重试窗口、外部副作用恢复和隐私要求确定 TTL、响应快照/资源引用及清理策略 | 0003, 0022 |
| 列表 API 分页参数与 cursor TTL | Proposed | 为 devices/characters/memories/persona versions/experiences/relationship events/assets 定义 page size、稳定排序、filter、cursor 绑定和过期行为 | 0022, 0023 |
| 聊天历史、清当前上下文与批量删除接口 | Proposed | 明确历史游标、批次限制、权限、预期版本及幂等，评审 iPhone 发起范围和离线提示。旧档身份无法对齐时，评审隔离归档项删除与回执 | 0008, 0009, 0011, 0022, 0023 |
| API If-Match 与 Idempotency-Key 的执行顺序 | Proposed | 同 key 重放应返回原结果；新 key 的 stale If-Match 返回 409；确定授权撤销后的结果访问规则 | 0022 |
| IPC sender identity 与 transport | 待 Spike A/ADR | 比较 UDS/stdio/loopback 的进程身份、认证、重放保护和跨平台维护成本 | 0021 |
| Command envelope 条件必填字段 | Proposed | 按命令类别明确 expires_at、correlation_id、permission_version、policy_version、generation 和 principal | 0003, 0015 |
| Event payload schema approval | Proposed | 对 27 个事件逐项审批 payload、scope、sensitivity、retention、ordering、replay 和兼容窗口 | 0003 |
| 生产数据库 baseline 与 migration 序列 | 待数据库评审 | 将 schema-draft 与 relational _v2 reference SQL 收敛为编号 migration；定义支持的升级起点和 quarantine | 0008, 0014, 0023 |
| iPhone 缓存加密与丢失设备清理 | 待安全 Spike | 明确本地缓存密钥、Keychain 生命周期、撤销离线窗口和恢复策略 | 0015, 0023 |
| 备份加密、RPO/RTO 和恢复目标 | 待 Founder/运维评审 | 明确备份威胁模型、密钥恢复、可接受数据丢失/恢复时长并安排演练 | 0015 |
| 日志/诊断保留期限和容量上限 | 待隐私/运维评审 | 定义本地滚动容量、保留期、崩溃转储同意和诊断导出脱敏 | 0011, 0015 |

| SQLite baseline schema version 与最低运行时 | 待架构/平台评审 | 确认 SQLite 最低版本、WAL/FTS5/backup API 能力和支持升级来源 | 0008, 0021 |
| Core 与 device-sync schema canonicalization | Proposed | 将 devices/installations/pairings/sessions/cursors/inbox 的多个草案代际收敛为唯一目标模型 | 0023 |
| Event Inbox 唯一物理模型 | Proposed | 合并 event_inbox/event_inbox_v2 字段，定义 lease、retry、conflict 和 dead-letter | 0003 |
| Event Outbox envelope persistence | Proposed | 明确 owner/scope、schema_version、payload_hash、correlation/causation、发布租约和保留 | 0003 |
| Tombstone watermark 与 consumer acknowledgements | Proposed | 定义单调水位、消费者集合、备份合并和旧副本安全清理条件 | 0011, 0020, 0023 |
| Snapshot manifest 与 iOS cache generation | Proposed | 定义 snapshot_id/watermark、分区 hash、staging/atomic swap、cache generation 和失败回退 | 0023 |
| iPhone cache encryption/key destruction | 待安全 Spike | 选择 Keychain-backed cache encryption、丢失设备撤销和下次连接清理方案 | 0015, 0023 |
| Offline command eligibility | Proposed | 按命令副作用/授权/expiry 划分可离线草稿、可重放命令和禁止排队命令 | 0023 |
| MediaArtifact/AssetFile 物理元数据 | Proposed | 决定 DB metadata 与文件系统 manifest 的权威边界、引用计数和垃圾回收 | 0018, 0027 |
| Retention classes 与 tombstone horizon | 待产品/隐私评审 | 确定聊天、记忆、观察、诊断、缓存、备份和 tombstone 的保留/清理条件 | 0011, 0008 |
| Restore 时无法取得最新 tombstone 水位 | Proposed safe behavior：隔离 | 决定可用权威来源、备份携带水位和恢复隔离解除条件 | 0008, 0011, 0023 |
| Production migration supported-from versions | 待数据库评审 | 明确 M0001-M0009 阶段与正式 migration 编号、基线和升级兼容矩阵 | 0008 |

| Provider Processing Register 的实际接收方与数据条款 | 待实际配置/合同核对 | 从 DSH/Core 运行配置生成；核实端点、区域、数据类别、保留、训练用途、子处理方和用户控制，不允许推测 | 0011, 0015, 0024 |
| DSH 工具 capability ID 与 side-effect class | Proposed | 与 DSH 注册表、审批流和 Core 数据授权对齐；逐个工具确定 scope、目的、参数 schema、确认和 Unknown 恢复 | 0002, 0011, 0015 |
| Electron CSP/preload 与进程隔离基线 | Proposed / 待实现栈验证 | 结合最终 Electron/Native 架构确定 CSP、导航限制、签名校验和窄 IPC API | 0015, 0021 |
| macOS/iOS 本地数据加密范围 | 待安全 Spike | 区分 DB、WAL、资源、iOS cache、临时媒体、诊断和备份；明确密钥轮换/销毁 | 0015, 0023, 0024 |
| 备份加密格式与跨设备恢复密钥 | 待安全 ADR/Spike | 确定算法/KDF/密钥包装/恢复方案；Keychain 不能作为可迁移备份的唯一密钥来源 | 0008, 0015, 0024 |
| RPO/RTO 与备份频率/保留窗口 | 待 Founder 决策与实测 | 以个人数据可接受丢失量、恢复时长、磁盘成本和 tombstone horizon 为依据 | 0008, 0015, 0024 |
| 安全响应联系人、严重度与响应时限 | 待 Founder/社区治理确认 | 填入 SECURITY.md，明确私密报告渠道、值守人、披露协调和用户通知责任 | 0025, 0026 |
| 安全公告协调披露窗口 | Proposed | 结合维护者能力、修复复杂度和用户风险确定，不承诺未经确认的固定 SLA | 0025, 0026 |
| iOS Privacy Manifest / SDK privacy manifest 实际清单 | 待依赖锁定后核对 | 对每个 SDK/Required Reason API 与真实网络行为逐版核对 | 0024, 0027 |
| macOS entitlements/TCC purpose strings | 待最终平台实现验证 | 最小 entitlement；逐项权限说明与功能一致，拒绝后可用能力明确 | 0015, 0024 |
| 诊断/崩溃报告默认策略与保留期限 | Proposed：本地、用户主动导出 | 是否引入 crash provider/telemetry 必须单独审批、披露和更新 Data Inventory | 0011, 0024 |
| 社区安全报告响应能力 | 待社区运营评审 | Founder-led 维护模式下明确安全公告、补丁、撤回资源和维护者替补流程 | 0025, 0026 |

| Security incident commander 与备用响应人 | 待 Founder 确认 | Founder-led 治理需要指定安全报告收件人、不可用时的替代维护者、私密渠道和用户通知责任 | 0025, 0026 |
| Security disclosure / patch response policy | Proposed | 确定漏洞严重度、协调披露、受影响版本支持期和安全补丁维护窗口 | 0024–0026 |
| Provider data processing register review cadence | Proposed | Provider/endpoint/region/模型路由变化时重审；固定周期和责任人待确认 | 0011, 0015 |
| 发行时 Provider 实际流量核验方式 | 待平台/安全 Spike | 用合成标记核对实际 endpoint、数据类别、region 和网络外发，确认 Local-only | 0011, 0015, 0024 |
| DSH Tool capability mapping | Proposed | 将实际注册工具逐项映射到 Core capability、DSH approval、side-effect class、scope 和 idempotency | 0002, 0011, 0015 |
| 安全日志与审计保留分类 | 待隐私/运维评审 | 区分安全审计最小元数据、普通运行日志、崩溃转储和用户诊断包的期限/删除规则 | 0011, 0015, 0024 |
| iOS Privacy Manifest 与第三方 SDK Required Reason API 清单 | 待依赖锁定 | 基于最终依赖锁文件和实际二进制逐版审核，不使用通用模板代替 | 0024 |
| macOS Hardened Runtime / Entitlements / TCC 权限清单 | 待最终平台架构 | 对最终打包产物核对最小权限、用途文案和拒绝后的降级行为 | 0015, 0024 |
