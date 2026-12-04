# IOS-13 Spike C2 最终安全评审

**结论 C，暂缓生产配对。** 本机得到 Mac 硬件根、受限签发、同根 mTLS 和受控恢复的实测结果。iPhone 专用探针已安装。真机离线签名、局域网证明和重装隔离均得到实际回执。正式 Mac staging 的 Bonjour 注册及进程归属也已核实。系统权限观察缺项和整卷回滚的风险接受仍需安全评审。

2026-12-04，arm64 macOS 26.5.1 (25F80)，Xcode 26.6 (17F113)，iOS SDK 26.5。输入 C2 为 c2094f8205a5bb8682c00f8c6a7029d731cf01b4，C1 为 6b8826eeebce2cb6f2f3487229276a017959f6ac，base 为 7b1ac6f67bfd56d124519fa6006165840497ec3b。原包所有清单条目、索引中的 45 份 SSD 原件、bundle 前置条件、两级 parent 和 DCO 已核对。独立库自 base 回放至 C2 后 fsck 通过。新分支以 C2 为直接基线，最终 SHA、tree、DCO 和逐组散列见外部验收索引。

## 十项评审答复

| 问题 | 实测证据与决策依据 |
|---|---|
| 1. Host 根 | Mac 真实 Secure Enclave P-256。硬件键使用 WhenUnlockedThisDeviceOnly 和 privateKeyUsage。generic-password 的 decrypt ACL 经 SecKeychainItemCopyAccess 和 SecACLCopyContents 单独读取。每次只打开编译进本轮实验的专用文件型 Keychain 和精确 service/account。相同硬件上，内存保留的封装在删项后仍可重开同一公钥；精确删项和销毁所有封装副本具有不同的恢复语义。 |
| 2. iOS 安装身份 | 探针已将 SecAccessControl 放入 Secure Enclave 私钥属性。Simulator 完成生成、签名、CryptoKit 独立验签、重开、导出拒绝、精确删项及只读 missing。独立的真机离线命名空间完成相同步骤，私钥导出错误 -4，重开同一 SPKI，精确清理后 missing。专用探针卸载重装实见孤项，安装 ID、marker 和公钥三者均更新。当前 iPhone 16 Pro Max、iOS 27.2.1、有线配对、开发者模式及 DDI 可用。|
| 3. 正式 Mac 批准 | 正式 staging 已包含 Apple Development 签名的人工审批 helper。自动集成以独立签名标识、实际 AppKit 按钮和私有管道完成批准，并在批准提交前回读同一受监督 Host/Core 的代次。该项属于合成批准。另在真机独立 run 使用正式 staging 内未编入自动点击控制的 ClosureApproval。静态和运行中 SecCode 校验均通过，面板返回 approved，随后同一枚 SE 根签发的 iPhone 证书完成 mTLS、refresh 与 revoke。|
| 4. 最小 signer | 固定的 issue-host、issue-client，独立管理主体负责 bootstrap、删除与轮换。Darwin 提供 IPC peer 的 audit token；签名器验证 Apple anchor、精确 signing identifier、证书 OU、euid、审计会话和当前父进程。另向固定的原生 supervisor 查询存活状态，核对其签名和内核 PID/pidversion 与 bootstrap 固定的实例一致。专用 supervisor 校验解释器摘要和 C2 运行时文件清单，持有真实 Python Host 的私有父管道。Host 以 mock Core 启动，普通 Python 解释器没有签发权限。|
| 5. Pairing、Session 和 refresh | 同一枚 SE 根签出双端叶证书。真实 TLS 1.3 回环上的 pending 客户端不能取得业务 Session；批准后 bootstrap 成功，refresh 轮换，新 access 成功，revoke 后两代 access/refresh 均拒绝。到期检查依赖截止时间；请求遭拒时，物理 Session.state 仍可为 active。UI 应显示有效状态，审计保留原始写入状态和截止时间。|
| 6. 单库与整卷恢复 | C2 的单库还原由 witness 检出。远端已确认 main 与 witness 同世代回放可复活旧 access/refresh，本轮保留该反例。受控路径先落盘 quarantine，停止签发、监听和测试注册，确认白名单备份摘要，导入 staging，隔离旧账本，创建新根、新世代、新账本及 witness，原子替换当前指针，进入 READY_UNPAIRED；实测显式重配后新 Session 可用。|
| 7. 真机 Local Network | org.uaetheria.spike-c.privacy 的实际 App ID、Team 962554J6D3、签名叶证书、设备列表及最终 entitlements 均匹配。profile 有效至 2026-12-11 01:04:55 UTC。初装因免费开发名额已满失败（CoreDevice 3002 / MIInstallerErrorDomain 13），腾出名额后安装成功。真机前台 Bonjour browse/resolve、严格 DNS、应用内根、TLS 和设备证明已在同 run 完成。手机显示的 64 位十六进制指纹与 Host 独立验算值一致。首次安装的首次选择未观察。重装后镜像中实际出现「允许“Pairing Privacy Probe”查找本地网络中的设备？」；返回现场时原弹窗已消失，无法归属按钮操作者。后续新 run 回读系统 DNS policy-denied -65570，探针专属设置的开关为关，授权打开后重新发现成功，双端指纹一致。|
| 8. 交付应用权限归属 | 当前远端 main 与 PR #235 合并提交均为 d2b1b45b6f445039cd697c096a14fb1455795a89，tree 为 58ca2e94a262a89bad71656504e082cf3e398dec。当前安装 build.json 报告该来源，主包现场验得 ad-hoc、CDHash c60870ca61685cd673383bd4d776b880e0f02c8f。独立 staging 使用其运行时与已安装嵌套产物，加本轮 Bonjour 与审批 helper、A28 Bootstrap 专项分支。逐件签名、更新 build.json，最后封主包并 deep/strict 验证。LaunchServices 离线运行实际路径、主程序 UUID 和 helper 的 responsible PID 相符。正式主包前台运行核得主程序 PID 80226、helper PID 80229、responsible PID 80226；mDNSResponder 在接口 15 登记该 helper，注册回调 0，退出时回收注册及 listener，接受请求 0。系统设置的本地网络列表中未找到 U-AETHERIA 或 ClosureBonjour 同名条目；弹窗名称缺少同期证据。|
| 9. 无法自动证明的事项 | 首次弹窗的实际点击、正式 Mac 设置归属、真实不同 Team caller、跨硬件恢复、正常登录密码变化、真实系统重启和断电均未验。无 Time Machine 目的地；已回读实验备份本身的文件清单，系统级备份排除效果未验。|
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


## 真机与正式 staging 的最后回读

| 场景 | 同一场景内的凭据和结果 |
|---|---|
| 首次真机离线预检 | 新建独立 SE 键，签名、独立验签、重开成功，导出 -4，清理后 missing。 |
| 初装 LNP 正向 | run faaab83e-536f-4a5b-9c0c-743de85e8105。用户提供的 iPhone 镜像图、真机 verified.json、Host 独立验签三者 SPKI 均为 04a120a4db603d4016b73f140d854ac88bc1ad2be268bd271d9c58f20f75a20c。 |
| 卸载重装 | 只卸载 org.uaetheria.spike-c.privacy。重装后首次打开读得 orphan=true；旧项退休，新 ID、marker 和 SPKI 均变化，新指纹为 f583db61d6a44e9221c25dae4b743567c9e59826968d7fddf444b0dbe9c0d306。 |
| 同 run 拒绝 → 设置放行 → 重试 | run 9b95d91b-8196-4fe0-a617-77b6c4c67dd0。设备回执及界面记录 DNS -65570；在专用 App 设置读到开关关闭，打开后回到同一探针，通过 Bonjour、严格 DNS、应用内锚和 TLS 验证。Host 重算新指纹并核对设备签名。原弹窗、真实拒绝、设置放行分别取证。 |
| 真机同根正式批准 | run c53651fa-9e45-4bbd-bc62-d31154590431。SE 根 DER SHA-256 为 88e4b2a3092c785da04f6ad5f10e9e631021408d6f4e17db1054e731bde469b1。该根同时签服务端和 iPhone 客户端叶证书。pending mTLS 不能 bootstrap，正式签名审批返回 approved 后新 Session 成功，refresh 轮换，旧 access 失效，revoke 后当前 access 与两代 refresh 拒绝。临时证书删除 0，复查 -25300。 |
| 真实锁屏与解锁 | 二次采样在断开镜像时由 CoreDevice 确认 passcodeRequired=true，恢复镜像后为 false。手机在 protectedDataAvailable=false 时实际读取返回 -25308，实际签名返回 -25308，无签名输出。恢复后记录与 marker 对应，重开同一把键，完整 Binding 相等。首次仅得到 observed=false，保留为缺样。 |
| 清理 | 两次 LNP run 都有注册释放、监听关闭、临时私钥移除回执。正式 Mac staging 注册回调 0，退出时无在途请求。最终手机 marker 和精确 Keychain 项只读 missing，探针已卸载，按 Bundle ID 回查为空。 |

同根集成使用单独受限私网夹具，允许的入口只有 challenge、redeem、状态和合成 Session 路由。叶密钥绑定本次实际 iPhone SPKI；批准 helper 取自签好的 staging 路径。该项的证明和 LNP 两个 run 分别归档。工程合入历史由外部索引提供：第一笔提交固定 signer、恢复和初次设备阻断，第二笔收录随后真实完成的现场证据与真机集成入口。
