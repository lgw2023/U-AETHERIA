# AVA-A17 本机文字服务凭据验收

## Finder 操作

先在「文字服务…」保存并离线核对草稿，再到「本机连接」核对资料、接收方与凭据引用。点击「停止本应用的连接并管理」，在安全输入框保存。重开原资料后，首次使用须核对恢复的草稿并点击「启用或应用修改」。替换和移除沿用相同入口。同一接收方、同一 grant 的用量延续。切换已启用的接收方之前，在 A14 显式停用当前服务。[本机操作说明](../operations/macos-installation.md)

## 凭据与回执

| 路段 | 传递内容与校验 |
| --- | --- |
| A14 → Core → 本机草稿 | Renderer 传服务草稿。Core 校验服务、Messages 地址、Owner、host_id 和 revision，返回非秘密 review。 |
| Bootstrap / launcher → 自有执行链退出 | 核对当前进程对象、PID、代次与 Core 回执。先保留草稿和选定目标，再由用户确认停止。外部 Host 独立运行。 |
| 安全输入框 → macOS Keychain | Bootstrap 持有对应 Core 的 Host 排他锁，以固定命名空间和精确 account 修改项目项。在此范围内核对操作及旧项代次。 |
| Finder 冷开 → Bootstrap → launcher → 自有 Host/Core | 精确查询选定项，值经私有管道交给 launcher，只进入新建 Host 的执行环境。普通配置、业务数据库、回执只含非秘密元数据。 |
| Core → DSH → Messages | Apply 和 DSH 初始化核对目标，实际 fetch 前复核地址、provider、引用、资料归属、路由摘要及鉴权来源。替换值的代次独立于 A14 grant。 |
| Renderer / WebView | 接收状态、引用、核对结果与聊天回执，使用排除凭据的子进程环境。空闲页面沿用现有健康状态回读。 |

## 证据

本机证据根为 `~/.aetheria-a17/run-AVhiyk/`。原始 trace、回执、数据库和构建包保存在仓库外。以下测试使用运行时生成的临时值。两个接收方均为本机 loopback，仅在内存比对鉴权头。

**交付状态**　原生功能矩阵已通过，连续 1800 秒可见常驻仍待完成。

### 原生结果

| 场景 | 实测结果 | 本机证据 |
| --- | --- | --- |
| 空资料首次配置 | 起始无 live-route.json。从原生服务页保存、核对、停止，自安全输入框写入 K1。LaunchServices 冷开后草稿、Owner 与目标恢复，显式 Apply 后两轮均送到 A。逐轮核对原生消息与回复、Core 的角色／会话／operation／turn／attempt，以及实际赋图与同一绘图命令的 completed 回执。 | `integrated-functional/turns-audit.json`、`integrated-functional/turn-1`、`integrated-functional/turn-2` |
| 冷开与替换 | 冷开恢复原角色、会话、历史及 grant，原用量为 2。停自有链后 K1 换 K2，A 只接受 K2，第三次请求沿用该 grant。 | `integrated-functional/first.json`、`integrated-functional/summary.json` |
| 接收方与资料域 | 同 ref 的 B 未装载时请求为 0。显式停用 A 才可准备 B。B 使用自己的 key。回到 A 时原用量为 3；另一个资料域同 ref 返回缺项。 | `integrated-functional/summary.json` |
| 移除与 Unknown | 移除后以同名环境变量重开，Core 报缺项，发送挡在本机，草稿保留。对已送达、回复未知的一轮，按原 operation、turn、attempt 只读对账。 | `integrated-functional/summary.json`、`integrated-functional/app/trace.jsonl` |
| 写入、退出和竞争 | 写入前及写入后中断分别恢复部分完成及已完成；并行客户端改变 revision 后，旧确认失败、原 Host 和草稿保留。Host 锁被占用时拒绝修改。重复点击及迟到移除只允许首个值生效，独立发 1 轮核对。 | `native-races/summary.json`、`integrated-fences.log`、`integrated-store.log` |
| 外部 Host | 已附着时无法管理其凭据；退出仍保留原 Host／DSH PID、来源与当时在途的一轮，随后正常完成。 | `final-regression/external` |
| 秘密与计数 | 管理请求、管理准入均为 0。主矩阵聊天 A 5、B 1，共 6 次准入、6 次匹配、0 次失配，含上述 Unknown。冷开时检查执行链 argv 和 Renderer 环境；以三份运行时合成值逐文件扫描资料、SQLite、日志、trace、回执、Manifest、证据及验收包共 196 个文件，明文命中 0。 | `integrated-functional/summary.json`、`native-races/summary.json` |

### macOS 签名与钥匙串

先用与正常包相同签名方式的短原型核对系统行为。同包在原路径冷开及搬移后均可读；另一 CDHash 读同项返回 -25293。真实缺项为 -25300。搬移位置尝试删除返回 -25244，回原路径清理成功。正常与验收命名空间对同一个 account 相互不可见。真实写、读、换、删和取消、拒绝、暂不可用等 OSStatus 的注入映射分别记录在 `prototype.log`、`integrated-store.log`。

完整正常包通过自身安全输入框再次实测。原 CDHash `8e7b318a0665d84f73c5472364eecd58faf3b984` 冷开及搬移后均装载。另一正常包 `03cdefa2a1e310357a9439cf80501bc4e0d3f343` 的当前 Host 未装载该项，窗口提示「系统授权并重新读取」并给出原包恢复路径。回原位置的原包成功移除。关闭编辑窗口后再次点击空保存，确认为空。管理阶段请求与准入均为 0，扫描 228 个文件。系统授权面板的人工允许、取消操作未执行。保留系统默认项访问限制。此 ad-hoc 包使用文件型钥匙串，Xcode 对控制系统交互的 SecKeychainSetUserInteractionAllowed 给出弃用警告。证据在 `final-signing/summary.json`。

### 连续原生常驻

截至本记录，连续 1800 秒仍待完成。一次在无遮挡状态最后采样到 1774.148 秒，收尾采样发现更高层窗口覆盖整个桌宠。整合 #170 后再次运行，副屏从当前会话的显示器列表消失，最后一次合格采样为 152.960 秒，剩余显示器各候选位置均有系统窗口遮挡。该事实仅由窗口几何和显示器数量确认。各中断段单独保存在 `interrupted.json`；时间没有拼接。最终正式验收、合并与日常安装须待有效连续段完成。

### 版本与回归

- 平台为 macOS 26.5.1 arm64、Xcode 26.6、项目 Python 3.12.13。正式验收包从干净提交 `a770a0a7f52b90c672d28f6e3d4a56f3d4572293` 构建，CDHash `51580dd5116d9314443a5e7edb253ffd64e06dbb`。同源码正常包与验收包含 100 个自有运行时文件，各有 107 个文件对象。独立包导入服装、表情、工作动作和样品核验模块，用合成样品分别核验 43 与 14 项。见 `integrated-qa.json`、`integrated-normal.json` 和对应 outfits 日志。
- 已集成外观 #163、后续 #167、#170，并保留 iOS #124。本报告记录独立原生功能回归及常驻的当前进展；打包输入、产品代码和构建脚本与最终提交一致。九项原生 A14／A16 回归及七项 Core 集成均重新运行，逐项退出 0。见 `final-regression/summary.json` 与 `final-core/core-integration.json`。
- 凭据与资料专项单测 13 项通过。Transport 在 Node 26 和最低 Node 22.12 的 SQLite 启动标志下均校验正向与错配目标。见 `integrated-fences.log`、`integrated-transport.log` 和 `integrated-min-transport.log`。各项均重新运行于正式包的干净源码提交。
- A7、A9、A12 真实试航保持 disabled，用量 2/2、3/3、3/3，新增真实 Provider 请求为 0。已完成的预检查见 `integrated-precheck.log`。GitHub Actions 保持关闭。

### 本机门禁记录

干净产品提交 `a770a0a7f52b90c672d28f6e3d4a56f3d4572293` 已通过项目 Python 3.12.13 四组本机检查。contracts、synthetic、art-preview、native-workshop 退出码依次为 0、0、0、0，起止提交一致，`clean_commit=true`。原始结果为 `/Volumes/SSD1/.aetheria-a17/product-head/u-aetheria-checks-2red6d0k/summary.json`。最终合并前须对含完整常驻报告的 PR head 重新执行。
