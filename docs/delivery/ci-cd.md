# CI/CD 与工程交付规范

**状态：现有文档检查说明 + Proposed 工程门禁。** 当前实现依据 [docs-contracts](../../.github/workflows/docs-contracts.yml)和 [avatar-contracts](../../.github/workflows/avatar-contracts.yml)；下列目标门禁不代表已经启用。

## 1. 当前仓库实际自动检查

| 检查 | 当前 workflow 行为 | 能证明什么 |
|---|---|---|
| OpenAPI lint | Redocly CLI 检查设计草案 | 语法/结构规则；不证明全部产品操作已有路由 |
| JSON Schema 与 Registry | 解析JSON，检查名称唯一、payload引用、生产者/消费者及指定字段 | 结构关联；不等于领域语义批准 |
| Payload fixtures | 运行 validate_protocol_contracts.py 生成最小样例并做Schema正/负向检查 | 选定结构约束；不等于跨客户端、权限或全部重放行为验证 |
| SQLite drafts | 在空内存库执行4份SQL草案并检查FK；运行归属负向样例 | 草案可执行及所列关系不变量；不等于一条生产升级链 |
| Reference Core | 执行已有实验模型的invariant tests | 该实验模型被测规则；不证明未来应用实现、平台或恢复能力 |
| M0 骨架 | Linux runner 执行 Python 标准库的 Host/Core、SQLite 和 IPC 测试 | 骨架命令与状态不变量；[真实 DSH 回归](../../m0/README.md) 在 macOS 独立执行 |
| Spike A | 在 Linux runner 执行合成 Host/Core/DSH 和本地 socket 测试 | 协议与故障夹具的断言；真实 DSH/macOS 证据见 [Spike A 报告](../spikes/spike-a-results.md) |
| Avatar source / synthetic | 检查公开仓库的源码资源边界，运行 Avatar 的 Python、Node 和几何合成回归 | 当前 source/synthetic inventory 与被测规则；不验证第三方模型或授权资格 |
| 原生 WorkshopPlayer | `native-workshop` job 在 macOS 15 编译普通及 instrumentation AppKit 桌宠，以内存合成图运行实际播放器并保存 JSON | 吃饭时序、动作取消/替换、表情裁切、镜像、缓存与计时器有界；不替代目标 Mac 的原始角色视觉与长时驻留验收，见[本轮报告](../quality/avatar-workshop-native-regression-2026-11-25.md) |
| 原生外观与工坊短时驻留 | 同一 macOS job 检查共用 PortraitView 的几何/alpha/镜像/离屏密度，生成 41 场景审阅册，并执行 120 秒实际 AppKit 驻留及减少动态的预期拒绝 | 合成输入使用显式进程内动态夹具，记录实际/有效设置，不写系统偏好；覆盖渲染、生命周期、缓存与资源记录。原画人工结论和两小时驻留另行记证，见[外观验收报告](../quality/avatar-appearance-review-2026-11-25.md) |
| 独立外观预览器 | `art-preview` job 运行 Node 逻辑测试及锁定 Playwright 的 Chromium 浏览器回归，保存截图与 execution.json | file:// 初始化、本地图片/八格导入、比例、控制与减少动态行为；不代表原生 macOS/iPhone 或图稿美术验收，见[运行说明](../../spikes/avatar/art-preview/README.md) |

docs-contracts 由其中列明的 paths 触发；avatar-contracts 对全部 PR 及 main push 运行，没有 paths 过滤。不同 workflow 的触发与检查覆盖范围分别核对，不能将某次无 workflow 运行误记为“全部检查通过”。当前工具安装版本尚未全部锁定；独立预览器的 Playwright 测试依赖已在模块锁文件中固定。

**当前未自动启用：** 全库Markdown文件/锚点检查、Feature/ADR/验收ID引用检查、OpenAPI breaking-change、Swift/TypeScript兼容fixtures、完整迁移升级、完整的 Secret/依赖/许可/生产资源扫描和平台实机测试。Avatar 的 source/synthetic 边界检查只覆盖其脚本明确列出的规则。全库引用可以在文档评审中人工或以临时静态工具检查，需逐次记录结果；不因此宣称持续CI门禁已建立。

## 2. 未来应用 PR 门禁（目标）

Monorepo/M0属于未来D7。届时按获批交付范围启用：

- Markdown链接、锚点、定义入口、Feature/ADR/验收追踪。
- OpenAPI lint、breaking-change、请求/响应/错误样例与客户端兼容。
- Command/Event Schema、幂等、条件字段和跨进程恢复fixture。
- 编号migration、支持升级起点、复合归属约束、删除和恢复测试。
- 对应模块的unit、contract、integration及必要E2E。
- Secret、依赖漏洞、LICENSE/NOTICE、资源manifest/哈希/分发权检查。
- 对应macOS/iOS Runner与实机矩阵；CI无法执行的部分附真实证据。

检查是否已启用以workflow/config及运行记录为准。必须分别记录Planned、Blocked、Passed和Failed。

## 3. 分支与提交

建议保护main，要求PR及适用检查；具体保护规则与Reviewer配置以实际仓库设置为准。Founder保留项目方向和正式发行权，日常审查可授权Maintainer。DCO sign-off已由CONTRIBUTING要求，自动强制校验仍为[OD-038](../implementation/open-decisions.md#od-038)。

跨文档变更按[协同规范](../implementation/documentation-coordination.md)检查定义入口和上下游，不把PR合并视为Approved、Validated或Frozen。

## 4. 构建产物与秘密

未来构建产物应可追溯至commit、依赖锁文件、工具链与环境，附SBOM、许可/资源清单、兼容矩阵和签名验证。私人YUI及用户数据不得进入公开产物。

签名密钥、Apple证书、公证凭据与发布Token保存在受控Secret Store。PR workflow不暴露发行秘密；正式发布采用受保护环境和最小权限。

## 5. 目标发布流程

PR评审与适用CI通过后进入内部构建、平台QA、候选发行评审、签名发布及发布后核对。具体证据由[发行管理](release-management.md)和[安全/隐私门禁](../operations/release-security-and-privacy-gates.md)规定。

失败时停止推广并按回滚流程处理。应用二进制回滚不意味着数据库可自动降级；迁移和恢复必须有单独证据。
