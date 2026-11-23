# Identity & Actor Domain Model

**Module:** MOD-01 · **状态：Proposed domain specification**  
**关联：** ADR-0014、ADR-0020；ID-001；Memory、Relationship、Conversation、Pairing。

## 1. 目标与非目标

定义稳定角色身份、经历参与者与关系主体，避免角色名称、模型资源、设备和 DSH session 混为同一实体。本规格不引入账号体系、多用户协作或社交网络。

## 2. 核心对象

| 对象 | 语义 | 生命周期 |
|---|---|---|
| Owner | 本地资料所有者/数据根 | 首版默认一个本地 Owner |
| Character | 有稳定身份、人格和共同经历的陪伴角色 | 创建、启用、归档、恢复、删除 |
| Actor | 参与某个事件或关系的行为主体 | 由 Identity 管理身份映射 |
| Installation | 应用安装实例 | 安装、升级、重装、卸载 |
| Device | 物理/逻辑设备 | 配对、重命名、撤销、替换 |
| Pairing | 某 Client 对某 Host 的授权关系 | 创建、激活、过期、撤销 |
| Presentation | 角色可替换的视觉/声音表现资源集合 | 选择、暂存、激活、卸载 |
| DSH Session | Agent 运行时会话 | 创建、恢复、轮换、结束 |

Actor 的候选类型为 owner、character、agent、system、external。类型是事件来源分类，不自动授予数据权限。Actor 的主体归属、展示身份与权限主体应分别建模。

## 3. 身份不变量

1. character_id 稳定且不可复用；显示名不是身份键。
2. 改名、换装、换模型、换声音、切换 DSH session、设备迁移不创建新 Character。
3. 同名角色不自动合并；同一 Owner 下不同角色的经历、记忆、关系和目标隔离。
4. Character Copy 必须生成新 ID。默认只复制用户明确选择的角色卡字段和可分发资源，不复制私人经历、关系、承诺、权限、配对和 Provider 凭据。
5. Import 明确区分更新现有角色与创建新副本；不得按名称自动匹配。
6. Archive 停止新回合与主动行为，但不等于删除；恢复保留原身份。
7. Delete 通过 tombstone 和数据生命周期策略执行；旧备份不得复活已删除身份。
8. Installation/Device/Pairing 与 Owner/Character 分离；重装或撤销配对不删除角色。

## 4. Actor 归属与主体判定

属于角色认知的 Experience 必须能分别解析以下归属与来源，不把概念字段清单当成所有 Event 的同一 wire schema：
- actor_id：谁执行了行为；
- subject_actor_id：该事实描述谁；
- character_id：哪一个角色经历/认知了该事件；
- owner_id：数据归属根；
- scope_id / visibility_scope：在哪个范围内可用；
- source_event_id：原始事件身份。

尚未指定角色的 Observation、安装级事件或系统事件按各自 registry scope 记录；不能为满足角色字段而伪造 character/subject。事件进入某个角色认知前，Core 必须解析所需 owner/character/actor/subject/scope，无法确定时保持候选或拒绝。

例如，用户说“我的同事喜欢咖啡”：actor 是 Owner，subject 是 External Actor；这不是 Owner 自己的偏好。角色说“我想安静一会”：actor 是 Character，subject 可为 Character。模型推测不得把 actor 自动改成 subject。

同名 external actor 不能仅凭姓名合并。需要用户确认或稳定来源标识；无法确定时保留为未解析主体，不将事实归到 Owner。

## 5. 角色生命周期

Draft → Active → Archived → Restoring → Active；Delete 是独立 tombstone 流程，不从 Archive 自动推导。

- Draft：角色设定尚未完成，可编辑。
- Active：允许按权限进行对话、感知、记忆和主动行为。
- Archived：禁止新主动行为和新回合；历史数据按保留政策处理。
- Restoring：恢复资源、投影和索引；必须先应用最新删除/权限水位。
- Deleted/Tombstoned：阻止读取和恢复；完整清理按数据删除操作状态完成。

角色删除、Owner 删除、设备撤销和资源卸载是不同操作，不能共用一个含糊的 delete 命令。

## 6. 权威数据与接口

Identity Service 是 Character/Actor 元数据唯一写入者。现有公共接口覆盖 POST/GET/PATCH /characters；复制、归档、恢复的公共 API 仍为 TBD，不能假定已经存在。其他模块通过稳定 ID 和只读 Identity Projection 协作，不直接修改身份字段。

M1.0 Core 为每个状态目录保留一个 Owner 与 Owner Actor。新角色拥有独立角色 Actor 和执行 Agent Actor，资料版本与身份分离。本机支持 Active/Archived 状态、复制和恢复。模型、衣装作为独立资料引用，正式资源切换和 tombstone 按各自契约推进。[M1.0 实现](../implementation/m10-identity-conversation.md) · [公开接口缺口](../api/operation-idempotency-pagination-matrix.md#7-m10-本机操作证据)

M1.1 为记忆主体新增角色范围内的 External Actor。Owner 确认后获得独立 ID，可在审核中把未解析的第三方候选关联到该 ID。原始发言仍由 Owner Actor 或角色 Actor 标识，已提交 Experience 的归属继续保留。[记忆主体实测](../implementation/m11-memory-pipeline.md)

## 7. 验收

- 两个同名 Character 的记忆/关系互不可见。
- 同一 Character 换模型、换装、换 DSH session 后 ID 不变。
- 角色复制不会复制私人关系、承诺、权限或配对。
- Actor 与 subject_actor_id 区分正确。
- 无法确认的外部主体不错误归属给 Owner。
- Archive 不触发主动行为；恢复保留身份。
- 删除 tombstone 优先于旧备份和导入数据。
