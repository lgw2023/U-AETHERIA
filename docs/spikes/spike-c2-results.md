# IOS-13 Spike C2 安全评审报告

2026-12-03 · Issue #236 · **建议进入安全评审，暂缓正式配对实现。** 本机已取得 Host 硬件根实际签证、iOS 安装身份、签名 Mac 审批入口、历史回执和普通数据库恢复隔离的实验证据。真实 iPhone 的局域网权限流程、交付应用实际触发的 macOS 权限提示，仍需一次有人在场的设备窗口。

## 2026-12-04 现场复核

决策维持 **C，暂缓生产配对**。以下第一轮和 C2 小节记录 12 月 3 日现场，包括当时的设备不可用和历史 31/31。本轮已核对 PR #235 合并、已安装 A28 基线和 iPhone 的实际开发部署状态。专用 profile 已生成并核验。初次安装被免费开发名额限制拦截；负责人腾出名额后安装成功，真机离线签名、同 run 局域网验签与重装孤项均取得实测结果。最小 signer、同根集成、受控恢复、真机门禁和正式 staging 分项见[最终评审](spike-c2-final-review.md)。

## 第一轮复核

核验锚点为 `7b1ac6f67bfd56d124519fa6006165840497ec3b`，tree 为 `f4ddb0927adace8ca45e3c89bd81ae36f9772cf5`，`aetheria_m0/store.py` 的 VERSION 为 21。第一轮 `6b8826eeebce2cb6f2f3487229276a017959f6ac` 的直接父提交即该锚点。本机 origin/main 指向锚点，本机 main 分支仍停在 c5a6227。旧 bundle 验证通过，旧 ZIP 的 SHA-256 与原回执一致，为 `e997096e9f314f5ec5f7cf3acb6e12b92acd865ba02ad03f9e5f0de9b684e65e`。C2 在原 IOS-13 干净工作树新建本地分支 `lgw/ios-13-spike-c2`。可从原分支及原 ZIP 复查第一轮全部源码。

第一轮 Python CA 随进程重建，测试协调器指定 CSR subject，Mac 批准由测试直接调用；回执只有 operation key，恢复前后的 SQLite 缺独立状态。C2 对这些问题逐项加了正、反向验收。运行平台为 Apple Silicon、macOS 26.5.1 (25F80)、Xcode 26.6 (17F113)、Python 3.12.13、iOS 26.5 Simulator。第一轮证据目录是 `/Volumes/SSD1/ios13-spike-c-evidence-1796283717173`，本轮是 `/Volumes/SSD1/ios13-spike-c2-1796290307130`。交接 ZIP 中的验收索引记录最终 SHA、组退出码和原件散列。

## Host 根的创建、重启和签证

`HostRoot.swift` 首次显式创建 Secure Enclave P-256 签名键。硬件访问控制为 WhenUnlockedThisDeviceOnly 加 privateKeyUsage。当前用户文件型 Keychain 的精确 service/account 保存 CryptoKit 可重开该硬件键的封装数据，外层项采用文件型 Keychain 的访问控制。重复创建返回 -25299。独立进程只读查询并重开，复核完整 SPKI 摘要；封装数据均被普通 raw P-256、PKCS#8 私钥解码器拒绝。Mac 单独的原生 SecKey 硬件导出探针有 -4 记录；C2 对实际签证根的证据是 CryptoKit 硬件类型、重开、普通私钥解码拒绝和实际签名四项。

`host_root_check.py` 用 asn1crypto 编码 X.509 TBSCertificate，将准确 DER 交给签名进程。根自签和两次不同叶密钥、序列号的签发都由该硬件键完成。cryptography 独立复核 issuer 签名，TLS 客户端持续使用第一张根的 DER，两个 listener 各自通过严格 DNS 验证，错名均拒绝。根公钥摘要同时作为合成账本中的 Host 身份。以原根重开可以使用原 Session；根删除后 public、sign 均为 -25300，显式新引导生成另一公钥，原账本中的旧 access、refresh 全部遭拒。私钥和系统信任设置未写入证据包。

**淘汰的接口组合。** 缺专用 entitlement 的 Data Protection Keychain 查询返回 -34018；强制 file-based Keychain 的永久 SecKey 实验取回的私钥属性缺少 token ID、extractable 为 1。该结果不能用于声明硬件托管。首轮 cryptography `CertificateBuilder.sign` 接受库的私钥对象，其接口没有 Darwin SecKey 参数。本轮采用标准 ASN.1 库编码、CryptoKit 签名、独立证书库验签，避免自行实现 DER 或椭圆曲线算法。正式 Host 应将签名权限限制为审定的证书模板并用专属签名身份保护 Keychain 访问。SSD 的 `rejected-legacy-metadata.log` 和 `rejected-file-key.swift` 留存负例。[Apple Secure Enclave](https://developer.apple.com/documentation/security/protecting-keys-with-the-secure-enclave) · [X.509 builder 接口](https://cryptography.io/en/latest/x509/reference/#cryptography.x509.CertificateBuilder.sign)

**拒绝证据。** 未授权访问组返回 -34018。另为真实签证程序创建独立一次性文件钥匙串，实际锁定后签证返回 -25293 且无签名，解锁后取回同一公钥。实验只锁该临时钥匙串；最后按精确项删除并移除该库。正常登录钥匙串的搜索列表在专项前后相同。跨硬件恢复、系统重启、用户登录密码变更和生产 ACL 升级仍待验。

## iOS 安装身份和私钥证明

独立 App 在自己的 Application Support 目录写入排除备份的 marker，Keychain namespace 由探针 Bundle ID 派生。安装 ID 与 marker 各自使用本机生成的 UUID；记录同时绑定 SHA-256(SPKI DER)。每次重开核对 marker、钥匙串记录及从实际私钥取得的公钥。设备用 SecKey 对包含协议标识、安装 ID、marker、指纹、Host、challenge、nonce、能力的字节串签名。Host 验 P-256 签名并复算指纹，对照自己的 challenge；同一 Host 的同一安装 ID 不能更换公钥或 marker。设备名称、平台和自报 UUID 均不能单独取证。

专用 Simulator 内实际安装 App、终止并重启、卸载、重装。重启时 ID、marker、SPKI 三者相同；篡改合成 marker 后隔离且保留现场。重装首次打开实见旧 Keychain 记录与缺失 marker，精确清理孤项后，三个值全部改变；新旧安装各自完成严格 TLS 下的设备签名核验，清理后复查两项 missing。进程级原生专项另走兑换、mTLS、AppKit 批准、凭据轮换和撤销。应用在自身显示完整指纹，Mac 使用 Host 从证书公钥重算的指纹；原生跨端专项核对这两份值。合成混用旧签名、新公钥及旧 challenge 均拒绝。

WhenUnlockedThisDeviceOnly 约束解锁可用和设备迁移；WhenPasscodeSetThisDeviceOnly 另外要求设备密码，移除密码会使该类项失效。设备 App 的 SecKey 创建明确选择 Secure Enclave，普通导出必须失败才继续。模拟器上注入锁定读取状态后判为 locked，并核实可恢复原身份。真实 iPhone 硬件、实际锁屏和移除设备密码未测；先前模拟器的 passcode 类添加、删除记录仅计 API 证据。[Apple Keychain accessibility](https://developer.apple.com/documentation/security/ksecattraccessiblewhenpasscodesetthisdeviceonly)

## Mac 本机审批与 principal

LaunchServices 启动 Apple Development 签名的 HostLab。真实 `aetheria_m0.host.Host.run` 在 0700 临时目录创建 Host 锁、0600 UDS、启动 mock Core。Host 对 AppKit 子程序同时验证 Apple anchor、指定签名 ID 和证书 Team，并对已启动 PID 做 SecCode 动态校验。审核数据和决策走父进程新建的私有管道。普通 Host socket 的 approve 请求、错误签名 requirement 均被拒绝。签名身份由管理入口固定；远端不能提交 principal。这覆盖本机受信任代码与当前 uid 组成的主体，用户生物识别和多管理员授权不在本轮证据中。

真实 NSAlert 展示自报名称与平台、安装 ID 摘要、完整公钥指纹、Host 挑战限定的能力。默认操作为取消。单独编译、单独标识的测试版在实际模态面板上触发三个 NSButton；人工版不编译测试按钮驱动。批准、拒绝、取消分别记录 uid、签名标识、Team、PID、时间、Host、challenge ID 和结果。同一 challenge 的第二次决策拒绝，面板打开期间跨过期限或 Host 停止都不会创建 Pairing。最终状态变更和审计同一事务提交。Core 代次、Host 身份、停止标志、pending 状态及期限均在提交路径核对。这里没有使用真人点击或声称用户实际确认过这一请求。

## 历史回执与幂等

`outcome` 的唯一范围为权威 owner、Pairing、原 operation key，附原类型、canonical payload 的 SHA-256 和原始持久结局。规范表示限定为夹具的字符串字段字典、键排序、紧凑 JSON、ASCII 转义和 UTF-8；digest 包括原 refresh 输入，数据库只存摘要。客户端可在发送前计算对账三元组。查询方必须先通过对应证书和关系验证。回执只有 `{"result":"committed"}`，不返还 Token、私钥、设备清单或权限快照。

原 25 项测试全部保留，其中两个成功回执的调用补齐新请求字段，原成功断言保留。新增 6 个测试方法覆盖原请求可重复对账、缺字段、改 payload、改类型、改 key、跨 Pairing、owner 变化、触发器中止写入、旧 Host、数据库恢复和安装签名。故意中止 outcome 插入时 Session 同步回滚；重复 receipt 行数不变。证书已撤销时连历史对账也拒绝。

## Host 重装与 Session 撤销

启动事务核对外部世代，记录当前 Host，关闭未完成的 challenge，撤销其他 Host 的 Pairing，并将其全部 Session（包括 rotated）同步置为 revoked。原 Host 进程继续使用旧对象也遭拒绝。专项在重装前保留两代凭据，重装后查询实际 SQLite，得到一条 revoked Pairing 和两条 revoked Session；两代 access 和 refresh 均拒绝。

## 普通数据库恢复实验

在同一台 Mac 的本地文件系统上，把普通业务备份目录和安装专用 witness 目录分开。每个事务先核对两个随机世代。写入后在同一 SQLite ATTACH 事务中更新两者，两个库都要求 DELETE journal、FULL synchronous。首次开库只允许两个空库；现存业务库缺 witness、世代不一致、旧 schema 无见证时进入隔离。外部接口 fail-closed，恢复操作不会自行补齐不匹配的标记。[SQLite 跨库事务条件](https://www.sqlite.org/lang_attach.html)

实测顺序为批准 → bootstrap → refresh 轮换 → 用新 access 实际成功访问 → 静止时复制普通 SQLite → 撤销 → 保留撤销后的库 → 将旧副本还原到原路径。恢复后的普通库仍可直接读到 active Pairing。Host 重开遭隔离，原监听器现场复查也拒绝两代 access 和 refresh。缺失 witness 时换 Host 打开同一旧库仍拒绝。SSD `db-1/` 及最终运行目录保留还原前、撤销后和还原后的真实合成数据库。

**结论适用于普通 SQLite 单库回滚。** 如果安装 witness 也被同一快照回滚，两份旧世代仍可能一致。生产恢复必须有独立于普通备份的安装存储和可信恢复入口；整卷还原、克隆、见证丢失或来源不明时，只恢复业务内容，隔离旧授权库，显式重建根信任和空授权账本，再配对。当前实验未提供可检测任意整机回滚的硬件单调计数器。双库写入成本、磁盘断电、witness 的备份排除与恢复工具均需另行审定。

## 真实 iPhone Local Network Privacy

**未执行。** 本机 CoreDevice 记录的 iPhone 16 Pro Max 为 unavailable。实验仅在 lo0 运行一次性 Host，完成 iphoneos 构建和 Simulator 上的严格 TLS、签名、清理。未观测真实 Wi-Fi、系统首次拒绝、从设置放行，或真人核对两端指纹。[Apple TN3179](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy)

一次窗口所需条件为一台已解锁、可供 Xcode 部署、与 Mac 在同一 Wi-Fi 的 iPhone，覆盖独立探针 Bundle ID 的开发描述文件，以及使用者操作手机。启动 `privacy_fixture.py` 指定 Wi-Fi 接口 → 签名运行本次生成的工程 → 前台点查找并首次拒绝 → 记录受限提示 → 在该 App 设置放行 → 返回并重试 → 核对 Bonjour 服务解析、专用根和名称验证、Host 对设备签名的确认 → 点清理并观察精确项复查 → 关闭夹具，核对监听、注册和临时私钥回收。只使用本轮引导下发的锚。若同一 App 已有隐私决定，使用专用的新探针标识并配套签名。

## Mac 签名、helper 与权限归属

| 对象 | 签名、运行或权限实测 |
|---|---|
| 已安装 `~/Applications/U-AETHERIA.app` | 主包 org.uaetheria.local、内嵌 org.uaetheria.petwindow、IdleState 均为 ad-hoc，无 Team；严格签名验证通过。各自的 designated requirement 为 cdhash，完整值在 installed-signature.log。实际启动代码由 Bootstrap 启动 Python session，再由 launcher 管理 Host/Core 和 helper。包中没有本轮 Bonjour 审批 helper。 |
| SSD 上的已安装包副本 | 使用本机真实 Apple Development 身份逐个签 helper 再签主包，Team 962554J6D3，deep/strict 通过；三个 designated requirement 含各自标识、Apple anchor 和证书条件，详见 signed-copy.log。改签会改变 helper 摘要，原 build.json 仍固定旧 digest/CDHash。该副本仅作签名比较。 |
| 独立签名 HostLab | 通过 LaunchServices 启动，以同 Team 运行真实 Host/Core 及审批子进程。读取 Darwin 进程责任诊断，Host、Core 和各审批 helper 的 responsible PID 均为 HostLab 主程序 PID；Host 停止后子进程收回、socket 移除。该诊断仅用于记录，授权使用 SecCode。 |
| 系统隐私提示 | **交付包的 Local Network 弹窗和系统设置条目未验收。** responsible PID 不能代替弹窗观察。需要按正式构建顺序签好实际 Bonjour helper、更新其清单、封签包含用途说明的主包，并由主包启动该 helper。一次前台触发时记录弹窗名称、设置条目及进程责任。现有开发证书可用，无需额外提供 Team ID。 |

## 性能复算

脚本读取三个日志的 raw 数组，用十进制复算。计时器包围一次完整 `self.wire("check", …)` 和成功断言。每次重新加载 TLS context、锚和客户端凭据，新建 TCP 和 mTLS 握手，执行 SQLite 校验并收回一帧；不含初次配对、服务启动和证书签发。日志标题曾写 status，实际路由是 check。每个样本先由原脚本 `round(ms, 3)`，中位数取第 15 与 16 项的均值，P95 取有序第 29 项（nearest rank）；展示到三位小数使用十进制 half-up。

| 原始日志 | 样本数 | 中位数 ms | P95 ms | 运行归属 |
|---|---:|---:|---:|---|
| wire-first.log | 30 | 1.066 | 1.174 | 首轮 22 项中另有一次 bind errno 49 |
| wire-fixed.log | 30 | 1.114 | 1.271 | 修复后运行，25 项通过 |
| wire-final.log | 30 | 1.1225 → **1.123** | **1.305** | 最终干净的 6b8826e，25 项通过，散列匹配 verification.json |

原报告与原摘要分别引用修复运行和最终运行。更新后的第一轮报告和本次转发摘要统一引用最终运行并说明另一组出处。旧 ZIP 保持原样。C2 新日志含额外双库事务成本，须单列；三次历史样本均为本机回环。[复算脚本](../../spikes/pairing-c/recount_wire.py)

## 未解决风险与保留的失败

首轮 bind、越组、Simulator 签名与启动失败保留在原证据目录。C2 保留 Data Protection entitlement 失败、legacy SecKey 属性不符、首次 codesign requirement 参数解析失败、外置盘上首次 LaunchServices 实验停在文件打开处的采样等。后者改用临时目录中的合成运行输入，原始结果归档到 SSD。未修改用户的系统隐私设置。工程 contracts 原脚本会直接执行 SQL 草案，按任务边界跳过该子项；其余实际执行情况和最终提交的工程组退出码见交接验收索引。

## 信任锚选择与实施决定

建议评审**每 Host 安装独立的应用内 X.509 根，带外核对根和 Host 名称，叶证书短期续签**。正常续签复用经核对的根和名称。计划根轮换须在本机明确启动新信任引导，旧关系整体撤销。疑似根泄露先停接入、吊销 Session 并通知已配对端，再从独立可信途径换根。恢复旧库遵循上面的隔离流程，禁止把旧授权迁入新根。这要求维护证书模板、Keychain 访问策略、丢失响应及恢复流程；代价包括人工重配和恢复期间的服务中断。

**正式配对实现的决定为暂缓。** 负责人可基于本包审查协议、硬件托管和恢复边界；真实 iPhone 权限、交付签名链的权限归属以及整卷恢复策略仍是进入正式实现的门禁。生产 Core、Store、LAN Gateway 和 IOS-11/12 业务接口没有改动。
