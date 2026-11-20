# AVA-001 Live2D 角色表现

- Status: Committed
- Priority: P0
- Platforms: macOS / iOS foreground
- ADR: 0005, 0018, 0021

## 目标
以语义动作、表情、衣装、口型和立绘呈现同一稳定角色。

## 资源
角色绑定 package_id/outfit_id；资源 manifest 声明动作、表情、口型、参数映射、许可、文件 hash 和兼容范围。

## 表现命令
Core 发语义意图，Renderer 映射资源能力。模型不得直接指定任意文件路径或参数。

## 换装
新 generation 加载；旧模型继续显示；新模型首帧成功后提交 receipt；失败保留旧衣装。

## 验收
改名/换装不改变 character_id；不支持动作返回 unsupported；渲染失败不影响文字聊天；切换中断后迟到 generation 不覆盖最新选择。

## 能力协商

Renderer 根据资源 manifest 报告 expression、motion、viseme、outfit、hit area 和 runtime capability。Core 发语义 intent，不依赖具体 Cubism 参数名。缺少某项能力返回 unsupported，并允许静态/通用表现降级。

## 状态与回执

Unloaded、Loading、Ready、Playing、Interrupted、Failed、Degraded。每次模型/衣装切换递增 generation；仅当前 generation 首帧成功回执可提交绑定。隐藏/睡眠/前后台变化应释放或暂停非必要资源。

## 关联规格

动作映射见 [Avatar Semantic Behavior Model](../../specifications/avatar-behavior-model.md)；资源校验见 [Asset Pipeline](../../specifications/asset-pipeline.md)；页面行为见 [macOS Pet Window](../../ui-ux/screens/macos-pet-window.md) 和 [Character Studio](../../ui-ux/screens/character-studio.md)。
