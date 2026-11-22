# Extension SDK 规范（提案）

**状态：Proposed；首版不承诺公开稳定 SDK。** 首版先稳定内部 Adapter 和资源包格式，再根据真实扩展需求发布 SDK。

## 1. 扩展类型

| 类型 | 例子 | 运行边界 |
|---|---|---|
| Provider Adapter | LLM、ASR、TTS、Vision | 受控请求/响应接口 |
| Perception Provider | 前台应用、窗口、用户分享截图 | 独立权限声明 |
| Avatar/Asset Package | 模型、衣装、动作、表情 | 声明式资源，不执行任意代码 |
| Tool Extension | DSH 工具 | 由 DSH 审批和执行 |
| UI Extension | 面板、设置页 | 沙箱化 UI API，后续阶段 |
| Integration | 日历、媒体、自动化 | 明确数据用途和外发范围 |

## 2. Manifest 最小字段

Manifest 必须定义：
- `id`：稳定反向域名标识
- `name`、`description`、`version`
- `manifest_version`
- `extension_type`
- `entrypoint`（仅可执行扩展）
- `api_compatibility`
- `platforms`
- `permissions`
- `data_categories`
- `network_endpoints`
- `dependencies`
- `publisher`
- `license_spdx`
- `signature` / package digest
- `content_rating`、`adult_content`、`depicts_real_person` 与资源包适用时的 `rights_evidence`

字段结构最终由 JSON Schema 定义；本提案不构成已发布 Manifest 契约。

## 3. 权限模型

权限遵循最小权限、用途分离和显式授权。权限名称应表达能力而非泛化的“完全访问”，例如：
- `perception.frontmost_app.read`
- `perception.window_metadata.read`
- `perception.screen.capture`
- `audio.microphone.capture`
- `notification.deliver`
- `network.provider.request`
- `memory.read` / `memory.propose`
- `avatar.presentation.request`

权限检查发生在调用时，不只在安装时。用户撤权后递增 permission_version，停止采集、取消排队工作并丢弃迟到结果。

## 4. 能力限制

- 扩展不能直接写 Core SQLite。
- 扩展不能绕过 Memory/Personality/Relationship 服务提交权威状态。
- 扩展不能读取未授权角色、Actor 或记忆 scope。
- 扩展不能将原始屏幕/音频数据写入日志。
- 资源包不能包含可执行脚本，除非未来单独建立代码扩展审核与沙箱机制。
- 扩展不能自行改变渠道内容策略或绕过成人内容分级。
- 网络访问必须声明目的地和数据类别；运行时按用户授权执行。

## 5. 生命周期

Discover → Validate → Review Permissions → Install → Configure → Enable → Run → Disable → Uninstall。每一步都应有状态和失败原因。禁用/卸载应撤销运行权限、停止子进程、释放资源并保留用户明确选择保留的数据。

## 6. 兼容性与安全

SDK 采用显式 API version 和 capability negotiation。破坏性变更通过主版本升级；旧扩展不兼容时禁用并说明原因，不静默降级权限。发布包需校验哈希/签名、依赖许可和来源。扩展崩溃不得影响 Core 和其他扩展。

## 7. 开发者体验

稳定 SDK 发布时提供：
- 模板项目与示例。
- Mock Core/DSH。
- 类型定义与 Schema。
- 本地调试工具。
- 权限模拟器。
- 契约测试套件。
- 打包、签名和发布指南。
- 迁移指南与弃用政策。

## 8. 交付阶段

首版：内部 Adapter + 声明式 Asset Package。后续：Provider/Perception SDK。最后才考虑任意 UI/Tool 扩展。每阶段须通过安全评审和第三方开发者试点。

### 候选用例：本地文档读取

Docling 原型可用于验证本地只读工具的边界。Host 在读取前核对用户选择的文件及授权目录，将解析交给隔离进程，并约束大小、解析时间、输出预算及允许的媒体能力。模型接收带来源引用的有界结果。文件读取、向模型接收方发送正文、保留提取结果分别校验授权，失败时提供明确状态。原型需完成隔离样本、目录权限、取消及实际安装验证。见 [来源记录](../evidence/neko-local/customization-audit.md)。
