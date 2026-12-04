# IOS-13 Spike C2 最终安全评审

**结论 C，暂缓生产配对。** 本机得到 Mac 硬件根、受限签发、同根 mTLS 和受控恢复的实测结果。iPhone 专用探针已经签名，设备在安装阶段拒绝；正式 Mac 应用已核实离线启动归属。真人权限决定和整卷回滚的风险接受仍是准入门禁。

2026-12-04，arm64 macOS 26.5.1 (25F80)，Xcode 26.6 (17F113)，iOS SDK 26.5。输入 C2 为 c2094f8205a5bb8682c00f8c6a7029d731cf01b4，C1 为 6b8826eeebce2cb6f2f3487229276a017959f6ac，base 为 7b1ac6f67bfd56d124519fa6006165840497ec3b。原包所有清单条目、索引中的 45 份 SSD 原件、bundle 前置条件、两级 parent 和 DCO 已核对。独立库自 base 回放至 C2 后 fsck 通过。新分支以 C2 为直接基线，最终 SHA、tree、DCO 和逐组散列见外部验收索引。

## 十项评审答复

| 问题 | 实测证据与决策依据 |
|---|---|
| 1. Host 根 | Mac 真实 Secure Enclave P-256。硬件键使用 WhenUnlockedThisDeviceOnly 和 privateKeyUsage。generic-password 的 decrypt ACL 经 SecKeychainItemCopyAccess 和 SecACLCopyContents 单独读取。每次只打开编译进本轮实验的专用文件型 Keychain 和精确 service/account。相同硬件上，内存保留的封装在删项后仍可重开同一公钥；精确删项和销毁所有封装副本具有不同的恢复语义。 |
| 2. iOS 安装身份 | 探针已将 SecAccessControl 放入 Secure Enclave 私钥属性。Simulator 完成生成、签名、CryptoKit 独立验签、重开、导出拒绝、精确删项及只读 missing。真机尚无本次 SecKey API 回执。当前 iPhone 16 Pro Max、iOS 27.2.1、有线配对、开发者模式及 DDI 可用。|
| 3. 正式 Mac 批准 | 正式 staging 已包含 Apple Development 签名的人工审批 helper。自动集成以独立签名标识、实际 AppKit 按钮和私有管道完成批准，并在批准提交前回读同一受监督 Host/Core 的代次。该项属于合成批准。真实用户点击人工版及 iPhone 完整集成仍待验。|
| 4. 最小 signer | 固定的 issue-host、issue-client，独立管理主体负责 bootstrap、删除与轮换。Darwin 提供 IPC peer 的 audit token；签名器验证 Apple anchor、精确 signing identifier、证书 OU、euid、审计会话和当前父进程。另向固定的原生 supervisor 查询存活状态，核对其签名和内核 PID/pidversion 与 bootstrap 固定的实例一致。专用 supervisor 校验解释器摘要和 C2 运行时文件清单，持有真实 Python Host 的私有父管道。Host 以 mock Core 启动，普通 Python 解释器没有签发权限。|
| 5. Pairing、Session 和 refresh | 同一枚 SE 根签出双端叶证书。真实 TLS 1.3 回环上的 pending 客户端不能取得业务 Session；批准后 bootstrap 成功，refresh 轮换，新 access 成功，revoke 后两代 access/refresh 均拒绝。到期检查依赖截止时间；请求遭拒时，物理 Session.state 仍可为 active。UI 应显示有效状态，审计保留原始写入状态和截止时间。|
| 6. 单库与整卷恢复 | C2 的单库还原由 witness 检出。远端已确认 main 与 witness 同世代回放可复活旧 access/refresh，本轮保留该反例。受控路径先落盘 quarantine，停止签发、监听和测试注册，确认白名单备份摘要，导入 staging，隔离旧账本，创建新根、新世代、新账本及 witness，原子替换当前指针，进入 READY_UNPAIRED；实测显式重配后新 Session 可用。|
| 7. 真机 Local Network | org.uaetheria.spike-c.privacy 的实际 App ID、Team 962554J6D3、签名叶证书、设备列表及最终 entitlements 均匹配。profile 有效至 2026-12-11 01:04:55 UTC。CoreDevice 3002 的底层 MIInstallerErrorDomain 13 指向免费签名三个安装名额已满。真实首次弹窗、policy-denied、设置放行、同 run 解析、严格 TLS、设备签名和对端指纹均待实测。|
| 8. 交付应用权限归属 | 当前远端 main 与 PR #235 合并提交均为 d2b1b45b6f445039cd697c096a14fb1455795a89，tree 为 58ca2e94a262a89bad71656504e082cf3e398dec。当前安装 build.json 报告该来源，主包现场验得 ad-hoc、CDHash c60870ca61685cd673383bd4d776b880e0f02c8f。独立 staging 使用其运行时与已安装嵌套产物，加本轮 Bonjour 与审批 helper、A28 Bootstrap 专项分支。逐件签名、更新 build.json，最后封主包并 deep/strict 验证。LaunchServices 离线运行实际路径、主程序 UUID 和 helper 的 responsible PID 相符。系统弹窗名称与设置条目须单独前台观察。|
| 9. 无法自动证明的事项 | 真机锁屏后的实际 read/sign、解锁身份一致、单探针卸载重装孤项、首次 LNP、正式 Mac 设置归属、真实不同 Team caller、跨硬件恢复、正常登录密码变化、真实系统重启和断电均未验。无 Time Machine 目的地；已回读实验备份本身的文件清单，系统级备份排除效果未验。|
| 10. 是否准入 | **C**。待设备与前台门禁关闭，并由远端安全负责人决定整卷快照边界、生产管理授权和恢复信任策略。当前代码仅存在于 Spike。|

## 签发语义和拒绝矩阵

叶模板使用标准 Go X.509 builder 生成 TBS，签名器进程内调用 SE，cryptography 独立验签。根名由根 SPKI 摘要派生；服务端 SAN 只有相应的 .local 名称，客户端只含 clientAuth、无 SAN。两类叶均为 CA=false、digitalSignature，EKU 分别为 serverAuth/clientAuth。serial 为随机正整数；有效期从签发前一分钟至签发后一小时。用独立解析器逐项核对扩展全集。

请求帧限 8192 字节，头、体共用两秒单调时限。六个定序字段绑定操作、requestKey、Host generation、Pairing、DER SPKI 和 policy_version。签名器自行计算准确载荷摘要；新签与取回历史结果均检查存活、授权、到期及 quarantine。数据库事务一次只允许一个写者。签名中到达的撤销在该事务后提交，撤销提交后的同 key 重试拒绝。提交失败时签名随事务丢弃；提交后丢失响应，以原请求取回同一张已提交证书。管理和测试请求驱动固定于实验构建，生产管理主体的分发、授权和防复制仍需评审。

覆盖正确 caller、同 Team 不同 ID、ad-hoc、shell 直接执行、伪造 PID/principal、父进程退出及实际 Host 退出；额外 Team requirement 实际不匹配。未持有另一 Team 的真实测试程序。CA、KU、anyEKU、额外 SAN、未知/重复扩展、路径、issuer、TBS 和任意期限等输入均越出固定语法并被拒。硬件根的外层 ACL 和硬件签名 API 分别取证。

## 恢复和持久性

业务导入只接受受信摘要对应的限长 JSON 和白名单字段。合成备份清单实际仅有 business.json。可信本地确认使用独立签名 AppKit 进程，在私有管道显示并确认摘要；自动验收驱动测试版按钮。旧授权代保留于 retired，旧审计以 SQLite 只读连接复核。新库逐表验证 Pairing、Session、challenge、installation binding、approval 和 outcome 为空。旧证书无法通过新 TLS 接入，原 pin 不接受新 Host；Bonjour 名称和未认证通知均不更新 pin。TLS 上下文重建，listener 配置不签发会话票据。旧 signer 关联在轮换时退役，重配使用新世代和新 Pairing。

在停止接入、导入 staging、隔离旧账本、根轮换、切换指针前五处实际 SIGKILL 恢复子进程。重新打开控制记录均拒绝接入。缺失/损坏 witness、错误根及未知备份摘要均失败。普通运行中的访问方必须通过同一恢复协调入口；试验没有证明任意外部进程不能复制或修改本机所有状态。

实测 SQLite 3.54.1，VFS unix，main/witness 均使用 DELETE journal 和 FULL synchronous；读得 fullfsync=0。双库写入使用同一 ATTACH 事务。本轮验证事务中止和进程崩溃。文件指针切换使用临时文件、fsync、rename 和目录 fsync。多文件、Keychain 与断电场景不存在本轮已验证的统一硬件事务。绕过受控入口并回放全部本地状态时，没有已证明的外部单调锚可自动检测。此处需远端安全评审决定风险接受条件。

## 运行边界与回归

真机离线包没有有效局域网输入。串行身份队列在重试和取消时使旧代失效，清理在在途调用结束后执行，随后只读检查 marker、记录和私钥项 missing。Simulator 新增专项在真实回环 TLS challenge 返回处控制交付顺序，排入重试、取消和清理；旧任务终止，重试未执行，清理后身份仍缺失。成功请求在 Host 留存 run、预期 DNS、锚与 SPKI 摘要及独立验签回执。LNP 夹具使用单独临时 issuer；同 SE 根 mTLS 集成另行计数。

签名和恢复的临时 Keychain 均精确删除，用户搜索列表前后核对。解释器的 Mach-O 身份和各原生组件的 DR、Team、CDHash、UUID 在 SSD 签名证据内。Host/Core 脚本只登记 SHA-256，其 Mach-O 属性为 N/A。完整运行日志、数据库和原生产物只留 SSD，外发索引使用相对证据位置与摘要。

原 31/31 属于 C2 历史。本轮只运行改动相关专项，不执行生产迁移、草案 SQL 或托管检查。历史性能沿用 wire-final，30 个样本，median 1.1225 ms（展示 1.123 ms），P95 1.305 ms。无新增性能结论。
