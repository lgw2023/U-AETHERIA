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
