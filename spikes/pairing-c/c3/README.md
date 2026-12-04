# C3 隔离验收入口

从 `spikes/pairing-c` 运行。使用项目的 Python 3.12 环境，安装 C2 的 cryptography 依赖，设置 `PYTHONPATH="$PWD:$PWD/../.."`、`PYTHONDONTWRITEBYTECODE=1`、`umask 077`。每次传入新的、尚未存在的输出目录。Apple 原生用例依赖本机 Xcode、Go 和已有开发签名。原始输出可能含私有路径、测试数据库和安装标识，仅留本机。

| 命令 | 实验边界 |
| --- | --- |
| `python c3/check_anchor.py "$private/anchor"` | 独立冷进程创建、撤销、整体替换两个数据库。在启动前后核对专用 Keychain 项；撤销后两代 access/refresh 均被拒绝。正常启动遇到不一致保持隔离。模拟终止另计。 |
| `C2_TEST_KEYCHAIN="$private/signer/synthetic.keychain-db" python closure/check_signer.py "$private/signer" "$identity"` | 在精确实验 Keychain 中签发；原生 caller 使用私有 Unix socket。默认二进制不含进程间测试屏障。用独立目录加 `--interlocked` 测签名中途的撤销排序。 |
| `python closure/stage.py "$private/stage" "$identity" "$interface"` | 从现装 A28 副本构建 staging。先签嵌套件，写 manifest，再封签主包。用 `open -n "$private/stage/U-AETHERIA.app" --args --closure-offline` 测启动归属。省略 offline 参数才会在所选私网接口触发 60 秒 Bonjour。回调、系统弹窗、设置和退出应分别取证。 |
| `python c3/check_phone.py "$isolated_simulator" "$private/phone" "$private/signer/approval"` | 三次独立短窗口；Simulator 直连 loopback，AppKit fixture 依次取消、拒绝、批准。核对双方时间线、安装摘要、权限前后的行数、撤销两代凭据和密钥项清理。需要专用 Simulator，本命令只卸载实验 App。 |
| `python privacy_fixture.py "$interface" "$private/window" --seconds 600 --approval-helper "$private/stage/U-AETHERIA.app/Contents/Helpers/ClosureApproval"` | 生成本次真机工程与预置的公共信任输入。在 600 秒内构建安装该工程、前台操作并核对两端事件。先拒绝局域网权限，再在设置放行，三次尝试分别在 Mac 取消、拒绝、核对并批准。通过轮换后的凭据验证时，Host 自动撤销本次实验配对。客户端退出路径精确清理实验会话和叶证书。期满换新工程。 |

手机窗口使用每次运行独立的软件测试 CA。硬件根的端到端验证由 signer 用例在 loopback 完成。生产 Gateway、CoreBridge 监听和生产数据库均不参与。

## 恢复范围

`AnchoredAuthority` 是 C3 实验入口。普通打开、初始化和显式换根分开。数据库写事务持有 SQLite 写锁时先推进独立 Keychain 标记，再提交两个 SQLite 文件。两步之间中止会消耗可用性，要求本机恢复。单库与两文件共同恢复均有新进程证据；实验清单只覆盖 auth 与 witness。能够替换 Keychain 或同账户执行受信工具的主体超过该模型。显式恢复沿用独立的 `closure/recovery.py`，只导入业务白名单，换根、换世代并清空授权。两个实验没有组成生产启动器。

## 签发接口

调用者必须是私有连接的直接父进程。signer 取得系统 audit token 并核对 PID、UID、审计会话、Apple anchor、Team 与准确 signing identifier。管理 principal 单独负责新根、轮换、撤销和登记已验证证明。测试 supervisor 是每个请求单独封签的原生 caller。部署用的长期 supervisor 和管理授权仍待设计。

签发帧是八个按行排列的字段：操作、幂等 UUID、Host 世代、Pairing、固定角色 SPKI、策略版本 2、challenge、已验证请求的 SHA-256。Host 模板以固定 bootstrap 字段替代设备 challenge。设备模板须命中管理端记录的当前证明；旧 challenge 不得重新启用。调用方不能选择 TBS、扩展、有效期或 issuer。设备证书可用于查询 pending，建立 Session 仍须本机批准。每个世代每种操作最多签发 12 个新序列号；60 秒内 Host 上限 2、设备上限 6。同请求重取已提交证书不消耗配额。上述数值为实验参数，尚未形成产品策略。
