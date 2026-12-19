# Outfit & Presentation Binding Model

> macOS Public Alpha 默认使用栖光 H01。下文涉及 DeepSeek 外观、八模型安装和返回旧默认形象的操作仅适用于历史本地版本。

**Module:** MOD-13 · **状态：Proposed resource binding contract**  
**关联：** ADR-0005、ADR-0018；Identity、Asset Manager、Renderer、Community Asset Policy。

## 1. 目标

将角色身份、模型包、衣装、动作/表情映射和当前展示绑定解耦，使换装不改变角色身份，资源缺失不损坏角色认知数据。

## 2. 绑定层级

- Character：稳定 character_id。
- Presentation Profile：角色的展示偏好与默认表现配置。
- Model Package：Live2D 模型/模型资源包。
- Outfit：衣装标识，可以是模型内衣装、独立模型或资源组合。
- Capability Mapping：语义动作、表情、口型和 hit area 到资源能力的映射。
- Asset Dependency：纹理、动作、表情、字体、音效等依赖。
- Active Binding：当前成功加载并确认的 package/outfit/generation。

Character 可以有多个 Presentation Profile（例如桌宠/聊天头像），但是否首发支持多套 profile 待产品确认；至少应允许多套衣装和用户选择默认衣装。

## 3. 数据语义

Binding 建议记录 character_id、profile_id、package_id、package_version、outfit_id、mapping_version、generation、selected_at、activated_at、activation_receipt、previous_binding_ref。

用户选中衣装只产生 pending selection；Renderer 成功加载并显示首帧后，Core 才更新 active binding。失败时保留旧 binding，并记录失败原因。

## 4. 资源关系

资源包版本不可变。Outfit 可引用同包或依赖包资源，但依赖必须固定版本或有明确兼容范围。模型更新不得原地覆盖已激活文件。资源移除前检查 active/historical references；存在引用时先替换、解除绑定或标记 unavailable，不删除角色记忆或历史消息。

## 5. 换装流程

Select → Inspect Metadata/License → Check Compatibility → Stage → Validate Files/Hash → Renderer Load → First Frame Receipt → Commit Active Binding → Release Old Resources。

如果加载失败，旧衣装继续展示；若没有旧资源，使用静态立绘/占位并允许重新选择。快速连续选择只提交最后一个 generation。应用退出/睡眠时保留最后一次成功绑定，不保留半完成选择。

## 6. 导入/导出

角色卡可仅包含资源引用；导出选项可包含用户有权携带的资源。不可再分发资源只导出引用/元数据，不复制原文件。导入后检查本地资源是否存在、许可是否适用、平台是否兼容；缺失时显示占位和修复入口。

## 7. 验收

换装不变 character_id；加载失败保留旧资源；重复选择不会并发覆盖；资源包版本不可变；删除资源不删除认知数据；异机导入正确显示缺失资源；导出遵守分发许可。

## 8. 本机 PetWindow 静态切片 R01（#152）

单一 Core Character 使用 `desktop-pet` profile。衣装 `base` 和 `work` 各固定一个版本 1 的单 PNG 包。入口分别为 `full/E02`、`work/W01`，包内容摘要为该唯一 PNG 的 SHA-256，映射 `static-1` 只提供一张全身图。工作室两种工作装样本描述同一衣装的不同动作能力。

Core 为窗口分配租期，在当前 Core epoch 内按角色及 profile 接受显式应用，产生请求 ID 和独立递增的绑定代次。预览只持有客户端图源。真实窗口绘制后回送完整候选身份，Core 比对当前 pending 后提交，完全相同的当代成功回执返回原结果。新选择、取消、退休及重启使未提交请求失效。SQLite 保存最后成功回执，重开客户端按包版本、映射与内容摘要校验本机安装并恢复。会话投递代次独立于衣装。其他资源类型与多 profile 契约仍为 Proposed。

### W01 的显式动作能力（#154）

成功绑定上的一次「合书至空手」使用独立的 Renderer 播放代次。Core 的只读 `outfit_inspect` 核验角色、profile、租期和 epoch，返回成功绑定及当前是否有 pending。开始播放、加载就绪与相位推进均核对这一身份。导入、Play、Stop、完成与动作失败均保留原成功回执。切换角色、预览、换装、恢复租期和关闭窗口都会退休该次播放。重开时继续从 Core 恢复静态绑定。

### E02 的显式动作能力（#156）

`desktop-pet` 的两个成功衣装各有一项可选完整动作。基础装读取 32 相位的取书、阅读、放书并回 E02，工作装读取 14 相位的合书至空手并回 W01。二者使用相同的只读 Core 复核和退休链。每次准备和相位推进核对所选动作的完整静态依赖、当前绑定和安装文件版本。播放代次仅在窗口内有效。双向换装沿用原首帧提交规则。[本机阶段记录](../quality/qiguang-pet-base-motion-r01.md)

### 已确认基础装上的手动表情（#158）

当前 renderer 租期与成功绑定回执分别保存在窗口中。即使重开后的成功回执源于旧租期，手选仍须通过当前租期的只读 `outfit_inspect`。菜单、命令、准备交付和绘制确认核对角色、desktop-pet、租期、绑定与 pending。保持期间沿用窗口控制心跳检查归属。临时图源与候选代次独立于已确认入口。失败保留上一成功静态表情，动作从 E02 接管，恢复平静与生命周期取消会释放临时图源。工作装继续使用 W01。[操作与中断](../../spikes/avatar/pet/README.md#已绑定基础装的全身八表情)

### 显式返回默认 DeepSeek（#165）

默认成功记录使用迁移 013 的原 `pet_outfits.active` JSON。`ticket.outfit_id=default`、`package_id=deepseek-portrait`、版本 1 和 `mapping_version=portrait-1` 标识固定原件。`entry_route` 是精选包相对路径，`digest` 是 PNG 字节摘要。Core 保留角色、profile、epoch、租期、selection_id、binding_generation 和 activated_at。首次未绑定时 `outfit_state.active` 为 null，Core 断连通过错误返回。后发请求递增同一行的 generation。原租期内相同的当代回执可幂等取回原成功时间。

Renderer 在普通 PortraitView 的可见屏幕绘制后再次核对原图、覆盖层、请求代次、窗口和可见性。回执响应丢失时读取成功票据核对。已提交选择由既有健康读取捎带观察，关闭面板时 outfit_watch 按所知 selection_id 返回变化和租期归属。观察读不打开租期。各窗口对新的默认选择保存待机和手动模式，后续显式恢复自动沿用原跟随器。该窗口已处理的默认选择 ID 用于重开时保留后续手动操作或恢复自动的结果。

### 工作装三表情与会话回执（#181）

基础装与工作装的 E01、E07 各自从已确认衣装的表情包取图。Core 按当前 active ticket 复核登记的完整静态包身份、角色、renderer lease、pending 和 epoch，沿用原会话、surface generation 和命令有效期校验。静态跟随只检查成功绑定，实际换装才申请并提交首帧。每次可见呈现按 accepted、started、visual_committed、completed 推进。管理窗的预览拥有自己的队列、绘制代次和播放器。

工作装在 attentive、idle 和 unavailable 时回到 W01，thinking 使用工作装 E07，speaking 使用工作装 E01。会话失效或命令过期时退休当前请求。旧自动标记默认属于基础装。工作装在已确认后显式恢复自动才保存其自动资格，重开时从当前会话重读。[实窗和租期验收](../quality/qiguang-pet-work-expressions-r01.md)
