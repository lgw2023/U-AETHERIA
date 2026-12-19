# v1 公测候选

## 精简文字运行时

独立应用固定使用统一网关。首次配置为 DeepSeek 官方 Messages 接口、deepseek-flash、natural_chat_v1，只授权当前输入、角色身份和近期对话。连续记忆和模型邀请各有独立的授权、额度、发送前复核和撤销逻辑。旧 SDK 后台通道保持关闭。

普通定时问候的上限是 128 token。Flash 默认思考可能用尽这份额度，使流以 max_tokens 结束。统一网关只在普通 Flash 问候中显式关闭思考。带记忆提示的邀请保留已审核的 low 参数，前台以及连续提取保持原配置。截断、无效 JSON、主动沉默和过期凭证均不能触发展示。离线回归使用 `python3 -m unittest m0.tests.test_model_gateway m0.tests.test_proactive_generation`。

### 本机验收方法

从只读 DMG 复制应用，核对签名与文件清单。在短路径私有空目录放置单独签发的验收角色包和签名，仅用系统 PATH 启动。通过原生安全输入框和默认未勾选的钥匙串选项连接，退出后重开，检查服务和实际发送。使用合成会话，核对默认类别，再经 service_review、service_apply 和 cognition_api_review、cognition_api_authorize 分别确认接收方与单次提取。四类用四份独立资料，保留每份资料的十分钟间隔。核对候选类型、发送时间与撤权，候选不等同于已写入长期记忆。

另行确认模型邀请的授权和额度。缩时测试只在应用、Host、Core 均已退出的测试资料上预置下一次到期时间。运行时不改库，不填写消息、绘制证明或回执。核对实际生成、原生气泡、metal/invite-redraw、四阶段回执和撤销终态。最后从状态菜单清除并离线进入，核对钥匙串项消失、服务保留且 credential_missing、can_send=false。扫描资料、输出和包内文件，公开记录只保留统计与结果。
