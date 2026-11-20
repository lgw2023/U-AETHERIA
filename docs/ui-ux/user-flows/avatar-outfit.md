# Live2D 换装

1. 用户在 Character Studio 选择衣装/资源包。
2. 展示兼容性、许可、所需下载和资源大小。
3. Asset Manager 校验 manifest、文件 hash、相对路径和依赖。
4. Renderer 以新 generation 加载资源，旧模型继续显示。
5. 新模型显示首帧并回传 receipt 后，Core 更新当前展示绑定。
6. 失败则保留旧衣装，展示错误和重试入口。
7. 角色 ID、聊天、记忆和关系不因换装改变。
