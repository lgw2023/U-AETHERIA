# ID-001 角色身份与生命周期

- **Status:** Committed
- **Priority:** P0
- **Platforms:** macOS Host；iPhone 通过配对 API 浏览/提交允许的修改命令
- **ADR:** 0014、0020、0021
- **UI:** Character Studio、角色列表、首次启动流程

## 1. 目标

用户可以创建、查看、编辑、复制、归档和恢复角色。角色身份在改名、换模型、换衣装、切换 DSH session、切换设备后保持稳定。角色不是模型文件、Prompt、DSH profile 或某一段对话的别名。

## 2. 核心概念

- Owner：本地数据所有者。
- Character：用户创建的稳定陪伴角色。
- Actor：参与对话/经历的主体，可表示 Owner、Character 或其他参与者。
- Character Identity：稳定 ID 与显示名/简介等基本资料；初始 Persona 和表现资源是独立关联对象，不把整个人格或模型资源当作身份键。
- Character Presentation：模型、衣装、立绘、声音等可替换资源绑定。
- Character State：人格版本、记忆、关系、目标和经历等领域状态。

## 3. 用户流程

Create → Identity Setup → Initial Persona → Boundary Setup → Optional Asset Selection → Save → Character Home。

编辑校验当前领域版本；复制必须生成新 character_id，并明确区分 Character Card 与个人副本。默认只复制基本资料/用户选定的人设初始设定，不复制私人经历、关系、承诺、权限、设备配对和 Provider 凭据。归档停止主动行为和新回合，但按用户选择保留可恢复数据；恢复沿用原身份、重新验证当前权限，不补发过期任务。

## 4. 数据与权威

Core Identity Service 是 Character/Actor 的唯一写入者。稳定键为 owner_id + character_id；显示名不可作为外键。角色私有数据必须通过 owner/character 复合约束隔离。改名和换装不得创建新 character_id。

## 5. API 与事件

- POST /characters：创建角色。
- GET /characters：列出当前 Owner 可访问角色。
- GET/PATCH /characters/{character_id}：读取/编辑角色资料；当前 PATCH 用 If-Match 表达版本前置条件，并携带幂等键/请求追踪 header，body 只定义 display_name/description。领域 expected_version 与 HTTP If-Match/响应版本的映射仍需契约收敛，不能假定 body 已有 expected_version。
- 事件：identity.character.created、identity.character.updated。
- 复制、归档/恢复尚未在 OpenAPI/Command Registry 中定义；产品流程保留，接口与回执属于明确待补项，不得假定已有公共端点或 IPC 命令。

M1.0 的角色创建、编辑、基础资料复制、归档和恢复可通过本机验证 CLI 执行。角色资料和权限有版本记录，角色身份可跨 DSH Session 和 Host 重启恢复。[本机运行与接口范围](../../implementation/m10-identity-conversation.md)

## 6. 状态

Draft、Active、Archived、Restoring、Conflict、Unavailable。归档不是删除；删除/导出按数据生命周期策略单独处理。离线修改只保留 pending_local 草稿。

## 7. 权限与隐私

所有读写按 Owner/Character scope 验证。复制/导出前展示包含的数据类别。系统权限、配对凭据、Provider secrets 不随角色导出。

## 8. 验收

- 改名、换装、换模型、切 DSH session 不改变 character_id。
- 同名角色拥有不同 ID，记忆和关系隔离。
- 跨 Owner/Character 引用被数据库/领域校验拒绝。
- 角色复制默认不复制私人经历、权限和配对。
- 归档后不再触发主动行为；恢复后保留原身份。
- 离线修改明确标记 pending_local。


## 领域深化

Actor 与 subject_actor_id 的语义、角色生命周期、复制和归档边界见 [Identity & Actor Domain Model](../../backend/identity-and-actor-model.md)。

## macOS 本机已实现切片

AVA-A10 在快捷聊天接通空状态建角和三项资料编辑。角色身份、Actor 和空白 Persona v1 由 Core 初始化，名称可以相同。原生编辑固定角色 ID 和打开时的资料版本，另一个客户端保存后由用户核对草稿和新版本。创建及编辑都有 Owner 作用域的持久回执。iPhone 和公共 HTTP 接口仍按第 5 节的契约范围跟踪。[本机验收](../../quality/avatar-a10-character-editor-acceptance.md)

AVA-A13 接通按 Owner 与状态分页的原生管理窗。复制读取确认时固定的源版本，仅继承名称、简介和语言。归档保留会话与草稿，撤销排队任务并使在途回合的权限代次失效。恢复沿用原身份，当前投影重新校验 Memory 与 Persona。三个操作共享 Owner 作用域的持久请求键。[A13 本机验收](../../quality/avatar-a13-character-lifecycle-acceptance.md)
