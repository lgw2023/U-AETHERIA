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

下表记录干净实现提交 `a770a0a7f52b90c672d28f6e3d4a56f3d4572293` 的原生功能专项。正式常驻和更新签名包的证据另存于 `~/.aetheria-a17/closeout-zwC1lb/`。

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

### 构建与证据复用

| 版本 | 源码提交 | QA CDHash | 正常包 CDHash |
| --- | --- | --- | --- |
| 原生功能矩阵 | `a770a0a7f52b90c672d28f6e3d4a56f3d4572293` | `51580dd5116d9314443a5e7edb253ffd64e06dbb` | `8e7b318a0665d84f73c5472364eecd58faf3b984` |
| 本次正式常驻和日常包 | `1d1be7da975919b1791f0e6e0681c4fbe1adb60d` | `5acb50c351dfccf901e31c8de09ac7c5652863c6` | `8185bf70dc7eb070fad7a2a42cf28e88e339d8ff` |

候选提交 `510829ad659f2592af71ab83ef2851769630da32` 相对原生功能矩阵的源码只增加本报告。集成 iOS #168 后，两个包的 100 个自有运行时文件中，只有 `spikes/avatar/web/renderer.js` 内容变化。两包文件总数均为 107。完整路径与摘要见 `qa.json`、`normal.json`，逐文件差异见 `equivalence.json`。新包分别从包内导入服装模块，核验基础资源 43 项和工作动作 14 项；外观 #163、#167、#170 及 iOS #124 均已保留。

共享 Renderer 新增了对准备中模型的取消和资源清理。对应宿主测试 14 项通过。新正常包从 LaunchServices 冷开和搬移后都能装载其新建的验收项；换为原矩阵的正常包后，系统拒绝该 CDHash 装载同一项。回原位置的新包成功移除，管理请求及准入均为 0。关闭安全输入框后空保存验证通过，扫描 229 个文件。实际升级方向另取同签名旧包写入新建验收项，再以新正常包冷开，当前 Host 未装载该项，界面显示未授权及恢复入口。两轮都用原写入包回原位置清理。见 `shared-renderer-tests.log`、`signing/summary.json`、`upgrade/summary.json`。

凭据读取、Core/DSH 路由匹配、接收方隔离、原生安全输入、启动监督和对应测试脚本的源码未变。沿用实现提交的九项 A14/A16 原生回归、七项 Core 集成、13 项凭据与资料单测及 Node 26 / 22.12 transport 专项，原始退出码、工作树和提交见 `equivalence.json`。签名行为和长时资源观测采用本轮新包的实测结果。

### 正式连续可见常驻

2026-11-30，macOS 26.5.1 arm64，Xcode 26.6。以下为上海时间。

| 阶段 | 结果 |
| --- | --- |
| 预检 | 两扇窗口完整位于有效显示区域，当前 Space、原生可见及几何无遮挡均通过。两轮 loopback 聊天均产生新原生赋图和同一命令的 Core completed 回执，核对角色、会话、operation、turn、attempt、接收方及原生正文。 |
| 正式测量 | 14:17:58.096 开始，14:48:00.135 取得末次合格几何样本，连续 **1802.097 秒**，共 61 个采样点。Renderer PID 16535，桌宠窗口 50807，Bootstrap PID 16524，连接窗口 50801，显示器 ID 3。逐点核对上述身份、当前 Space、两窗完整落屏、无遮挡及九个进程身份。 |
| 封存与退出 | 14:48:00.155 保存资源、几何、预检回执和每个采样的哈希后触发退出。14:48:01.244 完成退出核对。launcher、Host、Renderer 的退出回执为 0，活动计时器 0，九个所属进程残留 0。验收项在独立清理阶段移除。 |

预检聊天 HTTP 和准入均为 2。正式段 HTTP、准入、凭据管理专用请求和钥匙串读取增量均为 0，安全输入框始终为空。跟随读取 152 → 7352，并发峰值 1，trace 丢弃 0，普通图及表情图缓存为 1 和 8。

| 进程 | CPU % 中位 / 峰值 | RSS MiB 中位 / 峰值 |
| --- | ---: | ---: |
| Host | 0.80 / 1.20 | 13.36 / 16.56 |
| Core | 3.60 / 5.80 | 18.00 / 21.00 |
| DSH | 0.00 / 40.00 | 4.48 / 208.09 |
| launcher | 0.10 / 0.30 | 19.06 / 22.00 |
| Bootstrap | 0.30 / 0.80 | 24.47 / 56.33 |
| Renderer | 2.30 / 3.60 | 28.84 / 75.12 |
| WebKit web | 0.00 / 0.10 | 6.97 / 14.14 |
| WebKit gpu | 0.00 / 0.00 | 10.34 / 16.42 |
| WebKit network | 0.00 / 0.10 | 6.84 / 11.09 |
| 同拍合计 | 7.20 / 48.80 | 134.38 / 440.77 |

本轮证据见 `formal/preflight.json`、`formal/turns-audit.json`、`formal/geometry.jsonl`、`formal/measurement-sealed.json`、`formal/exit-cleanup.json` 和 `formal/audited.json`。旧中断段独立索引见原证据根的 `interrupted.json`。例如，1774.148 秒段的最后采样时间为 11:21:13.907，收尾几何检查未通过；这段缺少 1800 秒合格样本。其余中断段、操作丢回执和写入中断注入均未计入正式时长。

### 最终受验提交与安装记录

最终受验提交可在仓库通过 `git log -1 --format=%H --fixed-strings --grep='docs(quality): seal the AVA-A17 visible residency'` 定位。从本轮签名包源码到该提交只更新本报告。四组门禁由项目 Python 3.12 在该提交上完整执行。最终完整 SHA、各组退出码、实际 merge、安装路径、实装 CDHash 与备份记录由关联 PR 及本轮证据根的 `delivery.json` 对账。[Issue #164 和关联 PR](https://github.com/lgw2023/U-AETHERIA/issues/164)

A7、A9、A12 保持 disabled，用量 2/2、3/3、3/3，新增真实 Provider 请求为 0。GitHub Actions 保持关闭。未执行系统授权面板的人工允许、取消或真实供应商鉴权。
