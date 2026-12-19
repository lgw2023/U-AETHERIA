# R-P7 单宿主

AppKit 进程持有 NSStatusItem、快捷聊天、陪伴设置、邀请提示和 Metal 浮窗。右键与菜单栏共享同一菜单。使用现有的 QuickChat 和 ProactiveCompanion 原生控制器，构建时排除旧肖像播放器。编译入口为 `bash spikes/avatar/native/build.sh <绝对输出目录>`。

Host 继承父管道，EOF 即退出。UI 请求在私有 host.sock 两端核对 Darwin 对端 PID，Host 在工作线程里复用已绑定的聊天和陪伴适配器。Core 通过独占 socketpair 交换动作快照和带随机挑战的回执。Core 重启、会话变化或窗口失效时撤销旧帧。无响应时结束 UI 和自有 Host。移动时旧锚点失效，立即收起气泡，下次邀请使用新位置。

沿用 DesktopReceipt 对像素、时效、事件和窗口的核验。绘制见证还须与渲染进程同 PID。用户关闭时立即收回气泡绘制凭证，终态请求返回后清除脉冲，避免下一帧抢先把用户操作记为不可用，渲染撤销同步清除提示。原开发预览协议和旧应用继续单独构建。

本地验收可加 `-DPET_INSTRUMENTATION`，在隔离资料上使用 NATIVE_EXERCISE=chat 验证原生菜单输入和发送，或 invite 验证 mock 短周期下的两次邀请。关闭请求延迟 300 ms，验证跨帧后仍记为用户关闭。undrawn 刻意跳过一次绘制，预期无展示回执。后者需在已绑定测试会话启用陪伴。测试只合成窗口内事件。正式宿主不编入该入口。

## 空闲与邀请

空闲时投影每秒保活一次。绑定、对话和邀请状态变化会提前唤醒投影。没有变化的中性保活由后台线程应答，只带计数与窗口健康信息，不带锚点或绘制证明，也不能续签 650 ms 展示租约。计划到期前 1.5 秒内恢复真实窗口核对，认领初期按 40 ms 核对。主动陪伴空闲检查为每秒一次，认领时仍使用独立的 40 ms 守卫。只有串行的 presence 复用双向校验 PID 的连接，断线不重放操作。

原生窗口只对无输入、无邀请、无动作的中性微动合并 75 ms 内的重复提交。输入检查、眨眼、动作轨迹、发布前可见性与像素审核、120 Hz 摆动积分保持原逻辑。用 `python3 -m unittest m0.tests.test_desktop_heartbeat m0.tests.test_metal_receipt m0.tests.test_dev_metal` 核对心跳、拒绝旧帧和撤销。
