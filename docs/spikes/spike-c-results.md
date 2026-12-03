# IOS-13 Spike C · Mac–iPhone 可信配对验证

**评审结论（2026-12-03）**　建议把「每个 Host 安装独立的应用内信任锚、按名称验证 TLS、安装密钥证明、Mac 本机批准、证书绑定会话」送交安全评审。Mac 和 iOS 26.5 Simulator 已通过真实 TLS 握手、凭据轮换和撤销后的重连测试。生产 LAN 配对仍关闭。负责人需要决定是否接受应用自管根和相应的轮换、恢复责任。正式签名应用的权限归属、真机 Local Network Privacy 和备份回滚仍是门禁。

基线为 `7b1ac6f67bfd56d124519fa6006165840497ec3b`，tree 为 `f4ddb0927adace8ca45e3c89bd81ae36f9772cf5`，Store.VERSION 为 21。fetch 后从该提交建立独立工作树及 `ios/ios-13-pairing`。原检出处于其他分支且有未提交修改，本地 main 落后，均保留原状。已核对设计合并记录、Issue 正文及三条评论。较早 Spike C 文档中的同步部分由 IOS-14 承接。[Issue #236](https://github.com/lgw2023/U-AETHERIA/issues/236) · [PR #237](https://github.com/lgw2023/U-AETHERIA/pull/237) · [验收契约](../quality/ios13-device-pairing-acceptance.md)

## 已有工程边界

| 检查 | 源码与本机证据 |
|---|---|
| 启动与关闭 | 固定应用由 Bootstrap/launcher 启动自有 Host。Host 检查状态目录属主及 0700、取得排他锁，建立 0600 的 `host.sock`。Core 是子进程，Host 用继承的 stdin/stdout、限长帧和版本 hello 调用，监督异常退出并有限重启。父管道 EOF、退出信号或 stop 会停止接入、回收 Core/子进程并移除 socket。见 `aetheria_m0/{host,wire,core}.py`。 |
| CoreBridge | `clients/ios/core_bridge/bridge.py` 是预览测试桥。启动 mock Host，走 Host 的 UDS，再由 Host 经管道到 Core。本轮另起真实桥实例，实际绑定 127.0.0.1:52350，缺 Bearer 得到 401，正确 Bearer 得到 200。另校验唯一 Host 头、来源头和允许路由。关闭后端口、Host、Core、私有目录全部清理，审计中的 15 个用途计数均为零。 |
| Mac 签名 | 本机固定包 `~/Applications/U-AETHERIA.app` 标识为 `org.uaetheria.local`，arm64，最低 macOS 15.7。严格签名完整性检查退出 0，但为 ad-hoc，Team ID 缺失，designated requirement 绑定 cdhash。主可执行有 LC_UUID。当前证据无法证明跨更新签名身份稳定，也无法证明正式 helper 引发的弹窗归属。 |
| iOS 网络与权限 | App deployment target iOS 17.0，共享 Swift 包声明 iOS 17、macOS 13。后者是包下限。现有预览使用 ephemeral URLSession、限长响应、拒绝重定向、逐请求 Bearer。基线 iOS 源码无配对用 Network.framework、Keychain 服务、共享访问组、Bonjour 注册或安装身份。 |
| Mac Keychain | 现有文字凭据的服务为 `org.uaetheria.local.text`，仪器版为 `org.uaetheria.local.probe.text`，按精确 account 和默认文件钥匙串 ACL 查询。account 绑定 Owner、资料域、Messages 接收方、provider、凭据引用。资料目录派生的 host_id 不能复作 Host 配对公钥身份。Spike 使用独立服务前缀与每次运行的随机标识。 |
| 数据库 | 通过真正的 `Store(':memory:')` 从 001–021 建空夹具，逐表读取 SQLite catalog 和外键。含 SQLite 自带序列表共 93 张表、158 个外键约束。例如 characters.owner_id 指向 owners.id，conversations 的 (owner_id, character_id) 指向 characters 的 (owner_id, id)。perception_installations 属于感知域。生产库缺配对用设备、安装、挑战、Pairing、Session 表。完整清单在 SSD 的 schema21.json。 |

[Host 实现](../../aetheria_m0/host.py) · [预览桥](../../clients/ios/core_bridge/bridge.py) · [现有密钥契约](../decisions/0015-local-security-and-secrets.md) · [真实迁移入口](../../aetheria_m0/store.py)

## 八种身份

| 标识 | 谁建立、何时改变 |
|---|---|
| owner_id | Core 本地资料所有者。服务端从管理上下文派生，网络请求不能自选。 |
| device_id | Host 管理的逻辑设备记录，用于分组和整机撤销。iOS 无需向 Host 提供永久硬件序列号。夹具按批准创建新逻辑记录，跨安装归并待评审。 |
| installation_id | 一次 iOS 安装的随机标识，与安装公钥、安装容器标记绑定。重装/换机生成新值。 |
| host_installation_id | Mac 安装的稳定随机身份，绑定该安装根、预期 DNS 身份和本机资料域。缺密钥或重装须重新引导。 |
| pairing_id | Owner 批准一项 Host 安装与客户端安装关系后生成，可独立撤销。 |
| session_id | 一次签发产生的凭据记录标识，轮换另建一条。 |
| server_instance_id | 权威资料实例或恢复世代。恢复旧库时须隔离旧授权并更换世代；本轮未实现资料恢复协议。 |
| process_generation | Core 每次启动产生的运行时代次，用于拒绝旧进程结果。正常进程重启可沿用有效的安装身份。 |

## 威胁与信任引导

同 LAN 节点能够冒充服务名、改变地址、复制二维码、抢先兑换或保留旧 token。客户端能伪报名称及能力。设备可能丢失，Host 可能在批准、轮换、撤销或回包期间重启。保护目标是 Host/安装密钥、短期凭据、Owner 和角色目录的存在性，以及 Mac 用户是否真正批准了眼前这台安装。获控 OS 或已能操纵 Mac 管理界面的攻击者超出本次边界。

候选 QR 通过 Mac 本地屏幕交付预期 Host 安装、稳定 DNS 身份、专用根证书或其 SHA-256 指纹、挑战编号、单次随机数、能力和到期时间。传输根证书时可直接使用精确 DER；若 QR 只放摘要，必须在使用外部获得的 DER 前核对摘要。Bonjour 仅提供候选地址。夹具由私有协调通道代替摄像头扫描，实际执行精确 DER 锚定和 DNS 验证。未测试二维码解码器或人工短码，本轮不建议引入低熵手输路径。

手机提交用安装私钥签名的 PKCS#10 请求，其中含 installation_id、公钥、此次 challengePassword。Host 从已存挑战获取能力、Host 归属和期限。签名验证后可给该公钥签发仅用于证明占有的客户端证书；pending 时只可查该证书自己的最小状态。Mac 审批显示手机名称、iOS、应用版本、安装标识摘要、密钥指纹、请求时间和能力。名称和版本为设备自报。用户须与手边手机独立展示的安装密钥摘要核对，然后批准或拒绝。拍到 QR 的人能用自己的密钥抢占挑战，核对失败须拒绝并另发挑战。夹具机器比对完整指纹；生产双端确认界面的可用性待测。[PKCS#10](https://www.rfc-editor.org/rfc/rfc2986)

## TLS 候选与选择

| 维度 | A · 系统信任本地 CA | B · 应用限定 Host 安装根 | C · 公有 Web PKI 和稳定域名 |
|---|---|---|---|
| 身份与验证 | 每 Host 独立 CA 签发含 SAN 的 leaf，系统 TLS 栈校验链、名称、期限和用途 | QR 交付可信根和 Host 名称，NWProtocolTLS + SecTrust 只允许该根，校验 TLS server policy；未从 peer 接受新根 | 系统验证受信 CA、真实域名和 leaf；仍需独立绑定本 Host 安装与 Mac 批准 |
| 用户与成本 | 普通非受管 iPhone 手动安装描述文件后还需打开根的完全信任；受管 MDM/Configurator 有不同安装路径。信任范围超出应用 | 扫码、核对安装并在 Mac 批准。应用团队承担自定义验证、版本兼容、根保管和恢复测试 | 无用户安装根。但需要域名控制、证书签发/续期、DNS 管理与可用的本地地址解析 |
| 轮换、丢失、重装 | 同根续 leaf；根变更需要逐机更新/移除系统信任，旧根泄露影响信任它的客户端 | 同根同 SAN 续 leaf 已实测；根、Host 安装或受保护密钥改变须中断并重新扫码批准。单独 pin leaf/SPKI 会增加换钥操作，证书固定仍须检验期限和用途 | 公共证书正常续期。域名可迁移到新机器，Host 安装变化仍需重新配对 |
| 换机与离线 | 新 iPhone 装根、新密钥、新批准；已有根及有效链可离线验证 | 新手机扫码并建立新安装。已有锚和有效链可完全离线握手，现场不依赖公有 CA 查询 | 有效证书和可解析地址条件下可离线连接；长期隔离时续期和 DNS 服务是依赖 |
| 失败与撤销 | Host 撤销全部相关会话；根轮换还涉及系统设置 | 名称、链、用途、有效期、锚验证失败即停止。Host 权威撤销 Pairing，离线设备下次认证时清理 | 系统验证失败停止；公共 CA 的吊销/可用性不能代替 Host 本地即时撤销 |

Apple 对一般产品优先推荐默认系统验证；自定义 verify block 是需要额外审阅的特殊路径。B 的建议理由是离线消费设备无需向整机增加根，同时可按 Host 安装限制影响范围。实测用 `SecPolicyCreateSSL(true, expectedDNS)`、指定 anchors、anchors-only、禁止取网补链、`SecTrustEvaluateWithError`；发起连接的 IP 可变，预期名称来自受信引导。TLS 1.3 完成密钥协商。未安装根时默认 SecTrust 对有效测试链返回 -67843；B 接受初始及同根更新的 leaf，拒绝错误根 -25318、错误名称 -67602、过期 -67818、错误 EKU -67609。Mac 和 iOS Simulator 得到相同结果。A 的系统根安装和 C 的公网签发未执行。[Apple 本地 TLS](https://developer.apple.com/documentation/network/creating-an-identity-for-local-network-tls) · [Apple 手动根信任](https://support.apple.com/en-us/102390) · [ACME](https://www.rfc-editor.org/rfc/rfc8555)

建议评审标准证书注册实现及 mTLS 证书绑定凭据的现成实现。原型使用库生成、解析 PKCS#10 和 X.509，系统库完成 TLS；自有 RPC 只是验证批准与撤销顺序的夹具，不构成 EST、OAuth 或其他标准协议的一致性声明。[EST](https://www.rfc-editor.org/rfc/rfc7030) · [证书绑定令牌](https://www.rfc-editor.org/rfc/rfc8705)

## Host、设备密钥与恢复

| 事件 | 实测或恢复决定 |
|---|---|
| Host 正常重启 | 已用独立子进程重新打开同一份夹具账本，在新端口确认审批状态；再撤销、再次重启仍被拒。重启把所有未完成挑战置为过期。 |
| Host 重装、CA 丢失、根不匹配 | 换 Host installation 后重开旧账本，旧 Pairing 被撤销，凭据不可用。要求核对新 Host、重新引导并重新批准。不得从 Bonjour 更新 pin。 |
| 同根 leaf 正常更新 / 怀疑私钥泄露 | 正常续证成功。若旧 leaf 私钥泄露，仅换一张同根证书无从令离线验证者立即拒绝旧 leaf；需换锚/重新配对或另行审阅可信吊销机制。生产根和 TLS identity 的 Keychain/硬件托管、轮换窗口待验。 |
| 普通软件私钥 | CryptoKit P-256 软件私钥的 rawRepresentation 可从本轮普通 Keychain item 读出，在软件中还原并签名。Keychain 的数据保护等级与「私钥能否导出」是两个独立属性。 |
| Secure Enclave | Apple Silicon Mac 上由硬件生成，CryptoKit 签名和 P-256 KeyAgreement 成功。保存到 Keychain 的 dataRepresentation 在同机重新打开可签名；当作普通私钥字节加载失败。独立 SecKey 私钥调用 SecKeyCopyExternalRepresentation 得到 -4，无原始私钥。KeyAgreement 只作能力比较，传输仍用 TLS。 |
| Keychain 可访问性 | WhenUnlockedThisDeviceOnly 适合前台访问，不迁移到其他设备。WhenPasscodeSetThisDeviceOnly 额外要求已设密码，移除密码会使受该等级保护的项不可用。后者作为用户设备保存 refresh 或密钥引用的优先候选，需明确无密码时的产品提示。本机和模拟器 add/delete 成功，未更改设备密码。 |
| 重装、换机、备份 | iOS 26.5 Simulator 真实 uninstall/install 后容器标记消失，旧 Keychain 项的读取状态仍为 0。删除孤项再建钥，公钥身份随之改变。生产标记须排除备份、与钥匙串记录配对校验；缺标记、身份不符或跨机恢复均先隔离旧凭据。换机新批准，Mac 可撤销整个旧设备。真机备份/恢复与系统升级留待专用设备。 |
| 权限拒绝、无硬件、轮换 | Simulator 非授权 access group 写入 -34018，删除后查自有项 -25300。临时锁定提示解锁/重新授权，保留原安装身份；确认丢失或需轮换时先撤销旧关系，再生成新钥并批准。建议首版硬件不可用时停止配对；若产品选择软件降级，须显式标识、独立审批和重新绑定。 |
| 丢失设备、离线撤销 | Mac 可立即撤销服务端关系。离线手机无法远程清除；再次连接经可信 Host 确认不可用后，本轮原生探针清除了会话、客户端证书及私钥，并逐项查得 missing。网络暂时失败或证书不匹配不会被当作已确认的远端撤销。 |

固定应用当前的 macOS 文件钥匙串 ACL、Simulator 的模拟访问组和真机的数据保护钥匙串要分别验收。Simulator 在此 Mac 上报告 SecureEnclave.isAvailable 为 true，这个结果不能证明 iPhone 硬件行为。物理 Mac 得到的硬件结果单独保存。[Apple CryptoKit](https://developer.apple.com/documentation/cryptokit) · [Secure Enclave 密钥保护](https://developer.apple.com/documentation/security/protecting-keys-with-the-secure-enclave) · [Keychain 可访问性](https://developer.apple.com/documentation/security/restricting-keychain-item-accessibility)

## Challenge、审批与会话

| 状态 | 谁能推进、留下什么 |
|---|---|
| issued | 仅本机管理入口创建。夹具用 32 随机字节、90 秒 TTL，绑定 Host/能力。QR 内只有本次秘密，账本保留 verifier。每挑战最多 5 次尝试；Host 共享 10 秒窗口最多 12 次兑换，之后在窗口内统一拒绝。参数只用于实验。 |
| pending | 核验 CSR 签名、nonce 和绑定后消费一次挑战。相同原请求可取同一 pending 公共证书，改键或改内容不能再消费。此时数据库 Pairing=0、Session=0。持证和私钥才能经 mTLS 查询自己的 pending。 |
| approved / rejected / expired | Mac 本地审批在独占写事务中重查期限和状态。批准创建一条 active Pairing，拒绝保留终态，过期后不可再批准。网络没有 issue/approve/reject 管理路由。 |
| session active / rotated / expired | 经批准安装用 mTLS bootstrap 一次。短期 access 为 30 秒，refresh 家族最高 600 秒，轮换不延长绝对期限。服务端仅保存高熵 token 的摘要，绑定确切客户端证书、Pairing 和原请求标识。过期按服务端期限在调用时判定。 |
| revoked | Host 事务同时阻止新签发、旧 access、旧 refresh 和本次家族。检测到已旋转 refresh 被另一逻辑请求重用，会撤销关系及整个家族。同时刷新和撤销以事务提交顺序对账。 |
| unknown | 持原证书和 operation 查询 receipt。receipt 只返回是否提交；若秘密交付丢失，禁止重发秘密或自动换 key，保守恢复为撤销旧关系并重配。生产需要定义长期 receipt 保留及用户提示。 |

原生端到端证据来自 iOS Simulator 进程和 Mac TLS listener。安装私钥在 Security.framework 内完成 CSR 签名，Mac 上的可信测试协调器只负责用 ASN.1 库编码标准请求并代替本地屏幕批准。iOS 经 Network.framework 发起 redeem，使用取得的 SecIdentity 完成 mTLS，然后实际写入、更新并读回同一条 Keychain 会话。持久快照依次为 pending 时 0/0，轮换后 1 个 active Pairing 和 1 个 active、1 个 rotated Session，撤销后 1 个 revoked Pairing、2 个 revoked Session。原生客户端核对旧 access 拒绝、新 access 可用、撤销重连拒绝。Swift 前台探针亦已按 iOS 17 deployment target 对 iphoneos SDK 编译。

## Gateway、网络与权限

配对探针只有长度前缀 RPC，每次连接一帧，收发上限 8 KiB，有限队列和读取期限。TLS 验证先于应用路由。pre-auth 仅 redeem，后续 status/bootstrap/refresh/check/receipt 从握手取得确切客户端证书；错误统一回复 unavailable。批准和撤销通过本机 Authority。没有通往通用 Core RPC 的转发路径。未来仅在添加设备或获准会话窗口启动独立监听器，由签名 Host 管理生命周期，业务授权仍回 Core 校验当前 owner、scope、capability、permission version。

- 已实际绑定 lo0 的 127.0.0.1 和 ::1 动态端口。相同端口重复绑定得 EADDRINUSE；换地址/端口、重新验证同一身份成功，关闭后旧端口拒绝。真实 LocalOnly DNS-SD 注册、浏览、解析了假候选，TLS 返回链验证错误 20。系统防火墙只读查询为关闭。
- 夹具模拟暂停跨过挑战期限后批准被拒。物理 Wi-Fi 漫游/断连、真实休眠唤醒、防火墙开启时的正式签名程序入站规则尚未验证。建议恢复时重新发现并验证、清空未完成握手、在 Host 重查期限和会话。切勿复用断连前的业务授权。
- 测试服务类型为 `_uae-spike._tcp`，生产类型待选。前台探针 Info.plist 含该服务及 NSLocalNetworkUsageDescription。只浏览声明的特定类型，无需申请 iOS multicast entitlement。单独的前台权限探针只提供 TLS 握手，可指定一个私有 Wi-Fi 地址，10 分钟后退出；本轮仅在 lo0 启动。签名待测版的 helper 必须作为 app 子进程核验 responsible code；若后续改 launch agent，需核对安装/关联机制。
- **真实 iPhone Local Network Privacy 未验收。** 已生成可构建的独立测试工程、编译 iphoneos 产物及拒绝/设置恢复 UI。一次实机窗口中，前台点查找 → 首次拒绝 → 检查受限提示 → 在设置对本 app 放行 → 回前台重试 → 验证 browse/resolve/TLS 和设备签名/清理。签名 Mac 包另核对弹窗归属、helper 生命周期与系统设置条目。CLI 的网络豁免和 Simulator 均不能作为这两项通过的证据。[Apple TN3179](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy)

## 20 项负向测试

下表编号对应 `test_spike.py`。其中涉及重装、权限及密钥的系统行为另由 Apple 探针验证；失窃方、Owner、角色、设备和凭据均为合成夹具。

| # | 情形 | 实际断言与结果 |
|---:|---|---|
| 1 | 未配对读取角色 | 角色、设备、管理入口统一拒绝；pending 仍无业务 session。通过 |
| 2 | 挑战到期 | 到期限拒绝，观察过期后时钟回拨仍拒绝。通过 |
| 3 | 重复兑换 | 原样返回相同 pending 回执；同挑战改请求标识或内容均拒绝。通过 |
| 4 | 错误 Host | 错误 DNS 身份在 TLS 层失败，挑战内换 Host 同样失败。通过 |
| 5 | 伪造 Bonjour | 假服务即使有预期 DNS 名也因错误根失败。独立 DNS-SD 专项真实解析。通过 |
| 6 | 错误设备公钥 | 私钥与证书不匹配无法建立客户端身份；另一合法证书携旧 token 仍被拒。通过 |
| 7 | QR 被复制 | 复制者可排入 pending，但 Mac 可见指纹不同；拒绝后 Pairing 仍为零。通过 |
| 8 | 猜测与限流 | 五次错误后正确值也不能兑换；未知编号计入 Host 全局预算，下一窗口可用新挑战。通过 |
| 9 | 并发兑换 | 两个独立事务同时竞争，一次成功，一次拒绝。通过 |
| 10 | 同时批准/拒绝 | 只有一个终态；审计记录与 Pairing 行数一致。通过 |
| 11 | 撤销/刷新碰撞 | 无论先后，提交撤销后能拿到的所有旧/新凭据均失效。通过 |
| 12 | 旧 refresh | 原 operation 可对账，异键重放使整个家族失效。通过 |
| 13 | 旧 access | 轮换立即拒绝旧 access；新 access 和 refresh 在各自期限失效。通过 |
| 14 | iPhone 重装 | 新安装无法使用原 access；旧关系撤销后重新批准，新旧凭据不通用。另做 Simulator 卸载/重装。通过 |
| 15 | Host 重装 | 换 Host installation 后打开原账本，旧关系被撤销。通过 |
| 16 | 证书轮换 | 同锚正确叶续签成功，错根、过期、错名、错用途拒绝。通过 |
| 17 | Keychain 缺失 | 缺密钥时设备进入重新配对；原生精确项查询返回 -25300。通过 |
| 18 | Keychain 拒绝 | 注入拒绝使设备提示解锁并保留身份；原生未授权访问组写入得 -34018。通过 |
| 19 | 手机离线期间撤销 | Host 提交撤销，旧 access 与 refresh 下次提交即拒绝。通过 |
| 20 | 撤销后重连 | 新 listener、重开账本均拒旧凭据；原生设备收到认证拒绝后清除三类自有项。通过 |

另有 5 项覆盖端口/地址切换、凭据明文检查与延迟、能力/nonce/跨安装、跨暂停期限审批及真实子进程重启、有界帧与 Unknown 回执。25 项均通过。数据库秘密扫描检查实际挑战、access、refresh 和明文私钥标记；日志保留状态、计数和错误码。完整系统 crash/sysdiagnose 与生产日志脱敏尚待发行验证。

## 性能、原始失败与证据

实测环境为 arm64 macOS 26.5.1 (25F80)、Xcode 26.6 (17F113)、iOS 26.5 Simulator。最终干净提交的 `wire-final.log` 含 30 次独立回环 mTLS 连接和 `check` 凭据查询，中位数 1.1225 ms，展示为 **1.123 ms**，P95 为 **1.305 ms**。较早修复运行 `wire-fixed.log` 的同口径结果为 1.114 / 1.271 ms。两份日志各有 30 个原始样本。脚本计时包含客户端 TLS 上下文和证书加载、握手、SQLite 查询和回包。[三次运行的复算记录](spike-c2-results.md#性能复算)

未测 Wi-Fi 尾延迟、手机能耗、并发握手容量和长期时钟漂移。

| SSD 记录 | 原始观察及处理 |
|---|---|
| wire-first.log、wire-fixed.log | 首轮 22 项有 1 项错误。Mac 未分配 127.0.0.2，bind 返回 errno 49。改用已经存在的 IPv6 ::1，未修改主机接口。 |
| apple-1、apple-1.log | 首轮 Simulator 原生 Keychain 查询 -34018；首版探针只记录连接最终状态，丢失 TLS 拒绝原因，表现为 timeout。改为直接记录 SecTrust 回调的错误码。 |
| apple-2.log、apple-3、apple-4 | 仅给包签 ad-hoc entitlement 的尝试启动失败。按模拟器链接方式把独立访问组嵌入测试 Mach-O 的 __TEXT,__entitlements，成功读写。后续实测系统默认链、限定根、越组拒绝、重装与删除。 |
| e2e-state.log、real-bridge/audit.json、schema21.json | 原生身份握手与批准/轮换/撤销的 SQLite 状态计数，现有桥的 401/200 和关闭回执，生产 schema21 全量表/外键清单。 |
| 平台与清理 | 原生 Keychain 探针精确删除测试项并复查 missing，端到端的密钥、证书、会话均删除。PKI 临时文件和 SQLite 夹具退出时回收。LocalOnly 注册子进程随测试退出。SSD 保留首轮失败、最终提交的重新执行日志、Simulator 清理及门禁索引；交接包仅含源码和脱敏报告。 |

本机证据目录为 `/Volumes/SSD1/ios13-spike-c-evidence-1796283717173`。复现实验见[夹具说明](../../spikes/pairing-c/README.md)。

## 负责人待决与实施门禁

1. **信任引导和证书生命周期。** 决定是否接受 B 的应用限定根、正常 leaf 轮换与异常换根重新配对；选择经审阅的标准注册库、双端确认方式、CA/leaf 密钥托管、更新及失窃响应。本次验证了构件和顺序，未审定最终密码协议。
2. **丢失设备与恢复旧库。** Host 本地撤销已验证。备份若带回旧有效账本，单靠数据库中的 revoked 标志或时钟下界无法阻止回滚；需要由恢复流程隔离、独立的恢复世代/凭据销毁和显式重配。硬件失效、移除设备密码、真机备份还原及无硬件降级须单独裁定。
3. **生产 Gateway。** 需评审本地管理 principal、接收队列/握手预算、防滥用、公平限流、时钟跳变、TLS 中断与响应丢失，以及每个副作用前的最新撤权检查。本轮提供 1 个逻辑设备/安装的实验关系。跨安装归并、设备级批量撤销、证书注册库接入和配对 UI 均未交付。
4. **契约收敛。** OpenAPI 中 create/redeem 的 security: []、response 中 writeOnly 的 pairing_code、缺 approve/deny、pre-auth status、bootstrap/refresh/receipt、设备列表 principal 与分页均待设计。草案 SQL 不能充当编号迁移。OD-024 保持本机 IPC 后续评审；OD-028 提交本次证据；OD-026 的同步与 OD-029 的缓存/离线密钥销毁继续开放。

本轮在 Spike 分支交回，停止生产实现。下一步由负责人审查协议选型与上述门禁。
