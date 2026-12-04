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
