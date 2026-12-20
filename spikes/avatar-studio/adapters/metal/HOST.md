# 原生 Metal 宿主对接契约

新聊天壳沿用现有 Desktop 和 Core 连接。聊天对象由会话选择决定，角色包只决定外观。下列字段来自 [project](../../../../aetheria_m0/desktop.py)、[Desktop](../../../avatar/native/Desktop.mm)、[Window](Window.mm) 和 [Motion](Motion.hpp)。

## 投影与回执

父进程和受管的 Core 通过私有 socketpair 逐行交换 JSON，每次一个请求。Core 发送 `{nonce,epoch,binding,packet}`。无会话时 binding 和 packet 为空值，已绑定也可能暂时没有 packet。binding 只含 `core_epoch`（32 位小写十六进制）和 `presentation_generation`（正安全整数）。Desktop 调用 `apply(binding,packet)`，切换绑定会中止旧邀约和语音，清空旧命令、序列和去重记录。空绑定不能接收投影。畸形绑定拒绝且不重置序列。

| packet 字段 | 约束 |
| --- | --- |
| core_epoch、presentation_generation | 与绑定完全一致 |
| sequence、command_id | 严格递增的正安全整数、64 位小写十六进制。替换后旧命令不能复活 |
| expires_at | Unix 毫秒正安全整数，接收时满足 `now < expires_at <= now + 2000` |
| phase | idle、listening、thinking、speaking |
| style | null 或仅含 state 和 intensity。允许 engaged/moderate、settled/moderate、fading/low |
| invite | null 或仅含 event_id（32 位小写十六进制），后者仅允许 idle |
| turnExpression（可选） | idle 或 speaking 且无邀约时可用。无效值或冲突只剔除表情，保留其余有效投影 |
| memoryCommittedPulse、hasPendingReflection（可选） | 严格 JSON 布尔值。前者按新 sequence 触发，后者取上升沿。两者可触发短点头，受触碰、动作和邀约抑制。提交提示还会请求本地提示音 |

缺少必填字段、额外字段、错型、过期、重放或绑定不符时不接纳该包，不能续期。拒绝时旧的有效表情可保留至原期限。Core 的安静心跳仅含 nonce、epoch、heartbeat=true，不携带新投影。

回执原样返回 nonce 和父进程 pid。完整回执的 accepted、acceptedSequence（拒绝为 0）指本次接收，displayed、phase、style、gesture 指最近发布。frames、completed、callbacks、presented、retired 分别统计发布、完成、回调、正呈现时间和丢弃。desktop、visible、window、anchor、poolPeak、binding、wall、reading 描述宿主。心跳只回健康快照，不能替代完整回执或延长 650 ms 在场租约。

## 表情、局部输入和邀约

- [turnFace](StageMotion.hpp) 按 0–7 映射 neutral、happy、surprised、shy、pout、warm_laugh、serious、sad。annoyed 共用 4，comfort 共用 7。工作装把 0 映到 W01，1/3/5 映到 E01，其余映到 E07。
- [PointerView](Pointer.hpp) 提供局部指针，横纵注视、眨眼由动作时钟和绑定能力产生。固定眼和整帧动作保留原画。朗读时按帧读取 Desktop.mouthOpen 和 audio.viseme，有限开口值限制在 0–1，零表示闭口。speechRevision 变化会作废旧候选。注视、眨眼、mouthOpen 和挥手都没有独立 packet 字段。
- 手部轻点或双击触发手动挥手。主动邀约由 Core 投递 invite，每个 event_id 在本绑定内只消费一次。支持的外观可播放单次招手，短脉冲结束不等于动作结束。输入、失去可见性、换空间、换包、换命令、撤回、超期或 Desktop.cancel 可取消邀约，手动动作有独立所有权。
- proof 由宿主在同一窗口和表面完成审计与呈现回调后生成。presentedTime 为零时仅允许已核验的同帧重绘。后续回执由 [DesktopReceipt](../../../../aetheria_m0/dev_metal.py) 核查事件、序列和租约。聊天壳不能用 accepted、心跳或自造回执代替呈现证明。

## 本地控制和换包

[Badges](../../../avatar/native/Badges.inc) 管理本机勿扰、角色暂停和穿透。勿扰会中断朗读和主动搭话。暂停通过 companion.shortcutPause 修改角色搭话状态，按 settings.paused_until（Unix 毫秒）显示，快捷暂停为一小时，渲染继续。Desktop.passThrough 使指针穿透，独立控制条保留退出入口。这些状态均不写进 packet。

[StageMenu](../../../avatar/native/StageMenu.inc) 异步导入或选择，先验签、校验身份并用隔离进程预检，再切换受信快照。失败保留当前包。成功时 replaceStage 使旧票据失效，重建表面并保留绑定、序列及退役命令，跳过已消费的反馈。冷启动无可用包时仍可聊天。启动预检与热切范围见 [verifiedStage](../../../avatar/native/AvatarPackage.h)。

在本目录运行接收端回归（无需 GPU），Core 投影和心跳回归见仓库根目录的 `scripts/check_r.sh`。

```sh
xcrun clang++ -std=c++20 -fobjc-arc -Wall -Werror -framework Foundation HostTests.mm -o "$OUT/HostTests"
"$OUT/HostTests"
```
