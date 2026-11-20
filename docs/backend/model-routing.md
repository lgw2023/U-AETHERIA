# Model Routing

## 路由输入
TaskType、用户选定 Provider、模型能力、隐私等级、授权接收方、预算/延迟偏好、当前可用性。

## 候选任务类型
dialogue、memory_extraction、reflection、vision、asr、tts、embedding、moderation。

## 规则
1. 路由由 Core/DSH 配置共同执行，明确实际 Provider/model ID。
2. 发送内容前验证用途授权、接收方、数据类别和 retention disclosure。
3. 失败后只按用户配置的 fallback policy 处理；默认不跨 Provider。
4. 每次请求记录非敏感路由元数据和 policy version，不记录完整私密上下文。
5. 模型返回结构化候选，Core 校验后才持久化。
6. 供应商变更需重新评估数据处理与隐私说明。
