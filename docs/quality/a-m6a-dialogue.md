# M6-A 跨会话对话

前台仍用 deepseek-flash。先在已有全类别聊天授权下调用 cognition_dialogue_review，再以同一 review 调用 cognition_dialogue_authorize。paired_history_v2 使用已有本地回执，绑定角色、接收方所在授权、权限版本和历史边界。旧授权本身只允许用户摘录。撤销连续授权后旧回执不能单独生效。

- 以用户来源定位整个已完成轮次。历史未入队原文另查原始上下文及历史授权，拒绝无依据的补录、已撤回、重置、遗忘、拒绝及敏感轮次。后台提取、反思和章节仍只使用用户来源。助手参与前台检索，不提供事实证据。
- 近期对话保留双方角色，按对话预算成对裁剪。开场后保留至多两个近期摘要。字面检索覆盖原文，本地 ONNX 后台逐条索引，冷启动或超时退回字面检索。章节复用原始来源的语义分数，每类最多四组。跨项目偏好不因语义相近解锁。
- 无人名时允许相关第三方进入字面和向量通道，同名冲突仍排除。前台仅调整提示与输入校验。引用的旧回复按来源、双方摘要值、授权和上游依赖复验。遗忘使相关引用失效，审计原件仍依本机策略留存。
- 用 m0.tests.test_continuity、test_evolution、test_chapters、test_natural_recall、test_live_transport.mjs 与 continuity_integration 检查投影及 HTTP 出站。配置本地 AETHERIA_MEMORY_ONNX_DIR 后执行章节语义用例和 m0.tests.recall_load_benchmark。只在隔离库中验收。
