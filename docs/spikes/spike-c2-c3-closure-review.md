# IOS-13 统一候选复核

结论 C，生产配对关闭。共同基线 c2094f8。以 a971c33 为父提交，逐文件承接 a676547 的实际 Host 绑定及签名恢复确认。

| 文件（相对于 spikes/pairing-c） | 取舍及适用范围 |
|---|---|
| closure/HostSupervisor.swift、peer.h、peer.m | C2 Final，固定运行时、解释器及内核实例 |
| closure/RecoveryApproval.swift、mac_approval.py | C2 Final，签名本机确认与存活复核 |
| closure/signer.swift、check_signer.py | C3 八字段、幂等及限额，接入 C2 Final 存活门禁 |
| closure/integration.py、recovery.py | C3 证明登记；承接 C2 Final 的停止、确认与重配语义 |
| c3/anchored.py、anchor_item.c | C3 的独立 Keychain epoch |
| authority.py、c3/phone_host.py、apple/PhoneSession.swift | C3 的证明传递、负向会话和事件对账 |
| apple/Phone.swift、BoundInstallation.swift | C3 时间线；补按钮前置检查和 marker 属性回读 |
| privacy_fixture.py、closure/staging-helper.m | 保留 C3 发现回调与结果验证；引入 C2 Final 可关闭的注册对象 |
| apple/Probe.swift、apple_checks.py | 保留 C3 项目和夹具接口 |
| apple/AttendedSession.swift、closure/attended.py、device_build.py | C2 Final 专用现场正向，不覆盖 C3 路径 |
| 原 README、docs/spikes 历史报告 | 原件按各自 SHA 保留；C3 外发评审报告位于输入 ZIP |

## 受测对象和证据归属

| 来源 | 可引用证据 | 限定 |
|---|---|---|
| 原 C2 c2094f8 / tree 9ec0b8c | 原 31/31、wire-final、安装身份与恢复基线 | 历史运行，性能数据按原轮次保存 |
| C2 Final a676547 / tree 83218cb | 对应构建的 SE 根、真实 iPhone 锁屏及重装、LNP 拒绝后放行、批准及轮换撤销 | 原交付索引逐项注明受测提交；C3 引用该现场时沿用原归属 |
| C3 a971c33 / tree 9385a1d | 八字段、账本限额、独立 epoch、逐事件记录与 Simulator 决策回放 | 原报告在交接 ZIP；单独封签的 caller 未固定实际 Host |
| 本轮 046a626 / tree 95c1356 | 默认与屏障 signer、设备限额、五处中断及切换后冷启动、按钮、marker、stage 构建共 13 组退出 0 | 每组使用各自的合成材料与独立目录。追加验证及设备现场见交付件的专项索引，以每组起止提交和构建为准 |

C2 Final 原工作树及安装包、C3 原工作树及安装包和 Mac SSD 失败日志均按原目录保留。验收索引把自动 AppKit、Simulator 与人的现场决定分别登记。同一工作树的不同构建分别计算可执行文件摘要。

## 十项评审答复

| 问题 | 当前决定及依据 |
|---|---|
| 1 Host 根 | 首选每个 Host 安装持有独立应用内根。受控引导核对根和 DNS，TLS 校验完整链和主机名。计划换根需本机确认，新根重新配对。 |
| 2 iOS 安装身份 | 安装 UUID、marker、不可导出密钥和公钥摘要相互核对。原子写 marker 后设置排备份并从新 URL 回读，随后提交 Keychain record。重开时属性丢失或记录不完整进入隔离，须精确清理后再建。排备份标记只是系统提示。 |
| 3 Mac 批准 | 运行中签名、直接私有管道和本机 UI 绑定决定；自动化使用明确标记的 fixture。恢复确认还核对输入业务摘要。硬件现场取消和明确拒绝须逐案使用人的操作。 |
| 4 Signer | 验证 caller 的内核 audit token、父进程、UID、审计会话、Team/ID 及签名要求。另绑定经验证的常驻 supervisor PID/pidversion 和真实 mock Host 存活。新签及缓存读取在事务内复核，结果审计与成功一同提交，拒绝在回滚后新事务落盘。保留 256 行定长枚举/标识，仅用于实验诊断。 |
| 5 Pairing / Session | 安装证明与 challenge、payload、当前管理登记一致才签发；pending 不能 bootstrap。本机批准后才产生证书绑定的短期 Session。刷新与撤销依据持久状态。2/6/12 是 Spike 参数。 |
| 6 恢复与快照 | 信任配置中的 Host installation UUID 标识独立 Keychain epoch 项；控制记录中的根 SPKI 指纹来自实际根证明；授权 epoch 在 auth、witness 与独立项中比较；目录 generation 是每次恢复生成的 UUID。普通启动先检查控制记录、根及三处 epoch，缺失即关闭。可信来源的受控恢复仅导入白名单业务，换根、换目录、创建空授权，显式重配。整卷连同独立项回放时，单调性未获证明。 |
| 7 真机局域网 | 原 C2 Final 正向证据按原安装归档。本轮仅补 Mac 两种负向；每次查找对应独立 challenge，App/Host/SQLite 与证书、凭据清理共同确定结果。 |
| 8 Mac 权限归属 | 日常 A28 安装为 ad-hoc；本轮独立 Apple Development staging 固定主程序与嵌套件身份。stageProbe 仅运行 Bonjour helper，注册回调、responsible PID 与实际设置权限使用分别判定。 |
| 9 未测边界 | 系统重启、密码移除、跨硬件、系统备份还原、整卷所有状态回放、真实断电和正式发行签名仍未验收。过期输入状态回归已有确定修复，此前界面退出原因仍待证。 |
| 10 准入 | C。安全负责人需裁定长期 supervisor 和管理主体的信任、两个账本的一致性、可信恢复来源、最终签名及可接受的回滚威胁模型。生产配对继续关闭。 |

## 两个账本的结局

| 事件 | signer | Authority / 客户端 |
|---|---|---|
| 管理登记 | 同一 challenge 的世代、pairing、payload、SPKI 精确绑定，旧登记不可重新激活 | 私有管理调用代表 Authority 已验证证明。生产管理授权待评审。 |
| signer 已提交，Authority 提交失败 | issued 保留原证书；相同证明、请求键与有效策略可取回 | 通过触发器在 pending 更新处中止，无 Pairing、Session 或安装绑定提交；精确重试应回到 pending。 |
| 已提交后响应丢失 | 精确重试使用原 serial，不增加限额；同键异载荷拒绝 | 调用方依当前 challenge 与授权状态重试，缓存不能恢复已撤销关系。 |
| 撤销与签发并发 | SQLite 写锁串行化；签发先提交则有一行，撤销后新签与取回拒绝 | 本轮分别验证 signer 写锁及 Authority 状态。跨账本原子提交仍需生产协议。 |
| 恢复中断 | QUARANTINE 先于停服务写入。签到停止点后签发策略隔离，换根后旧世代 retired | 五个进程中断点在真实合成 active 状态后重开统一入口，复核旧凭据、监听与签发。切换成功后冷启动只见空授权。 |

## 新候选的专项入口

在 pairing-c 下运行，Python 搜索路径包含 pairing-c 和仓库根；每次指定新的受限输出目录及该目录下的 synthetic.keychain-db。完整命令、实际时间、SHA/tree、退出码、原日志摘要和清理结果见脱敏交接包。

- closure/check_signer.py 使用默认构建。--interlocked 单独构建竞态屏障；仅在该构建中设置 IOS13_LIMIT_FIXTURE=1 启用限额边界夹具，只平移隔离账本行的时间戳。
- IOS13_RECOVERY_CHECKPOINT 支持 stopped、staged、isolated、rotated、before-switch 和 switched，分别启动新进程和专用 Keychain。完整路径另验证旧 pin、旧客户端证书和新配对。
- c3/check_anchor.py 验证指定快照下的独立 epoch。closure/check_buttons.py 使用实际 XCUITest 按钮。closure/phone_check.py 验证 marker 故障、延迟回包及取消后的精确清理。
- 原始中止、重试与证据缺样均保留。本轮开发提交 df807ee 的旧证书负向遇到 TCP reset，夹具仅接受 TLS 异常而退出 1；后续夹具接受对端断开，并在同一监听端点实测新配对、批准和业务凭据。
