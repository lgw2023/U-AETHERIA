# Companion State & Context Projection

**状态：Proposed。** 本文定义 Core 如何将权威领域状态投影给 DSH、UI、Renderer 和 Proactive Engine。

## 1. 权威状态与投影

Core 保存权威身份、人格版本、记忆、关系、目标、承诺、权限和用户偏好。其他组件接收按需、按 scope、按有效期裁剪的 Projection，不得把 Projection 反向当作权威数据写回。

| Consumer | 允许接收 | 不应接收 |
|---|---|---|
| DSH Context Builder | 当前角色身份、有效人格字段、授权记忆摘要、相关关系/目标、当前边界 | 未授权原始截图、已遗忘事实、其他角色数据、凭据 |
| Avatar Renderer | semantic behavior、expression/motion/outfit intent、generation | 记忆正文、私人关系历史、Provider secrets |
| Proactive Engine | 有效触发摘要、用户主动偏好、DND、权限版本、忙碌状态 | 不必要的完整对话原文、无 scope 的屏幕内容 |
| iPhone Client | 当前角色摘要、授权缓存、消息、操作回执、同步版本 | Mac 本地凭据、未授权原始媒体、其他 Owner 数据 |
| UI Memory Center | 经权限过滤的记忆与证据引用 | 其他角色/Actor scope 的来源内容 |

## 2. Projection 版本

每份 Projection 带 projection_id、owner_id、character_id、source_versions、permission_version、generated_at、expires_at、consumer_scope 和 generation。消费方只接受当前 generation 和未过期 Projection。

## 3. DSH Context 构建

1. 从 Core 获取当前角色 Identity 与 PersonaVersion。
2. 按字段可见范围、用途授权和有效期筛选；用户锁定只禁止自动改写，不排除仍有效且获准展示的人格字段。
3. 检索相关 Memory；先做 Owner/Character/Actor/scope 权限过滤，再排序。
4. 添加当前对话和允许的近期 Experience。
5. 添加必要关系、Goal、Commitment 摘要，不注入无关历史。
6. 加入明确边界和工具审批上下文。
7. 对每段注入内容保留 memory_id/version/source refs；不将 Prompt 文本作为事实来源。

DSH session 不是记忆权威；新 session 必须从 Core 重新构建投影。

## 4. 更新与失效

PersonaVersion、Memory correction/forget、permission change、relationship scope change、character archive 和 host instance change 都可使相关 Projection 失效。权限撤回和遗忘使用强制失效；普通偏好变化可按短期缓存策略刷新。迟到响应若 generation 不匹配，丢弃并查询当前状态。

## 5. 角色连续性

角色跨模型、DSH session、设备和 Avatar 资源保持 Character ID 与 Core state 连续。模型切换不重置人格；换装不创建新角色；新会话不自动创建新关系；同一用户在不同角色的记忆严格隔离。

## 6. 验收

跨模型 session 连续性、遗忘后旧 session 失效、权限撤回使 Projection 失效、角色切换无数据串线、过期 Projection 不被消费、Renderer 不收到记忆正文、iPhone 不写入权威 Core 状态。
