# Frontend Architecture

## macOS
已确认 macOS Host / Core 的职责，Electron/Vue 桌面壳、Python Core 与原生 helper 的实现组合仍是 [ADR-0021](../decisions/0021-macos-ios-client-architecture.md) 的候选方案，选型见 [OD-014](../implementation/open-decisions.md#od-014)。

Host supervisor 负责应用生命周期和受控进程管理；UI 负责视图与 Live2D；业务写入通过 Companion API/Core application use case。若采用 Electron，Main 承担 supervisor/安全 IPC 职责，Renderer 承担视图，Preload 只暴露最小白名单 API，不暴露 Node、任意文件读写或通用命令执行。原生壳须满足同样的领域隔离，不由本页提前确定实现。

## iOS
SwiftUI View → ViewModel/Feature Store → API Client / Local Cache。View 不直接执行网络请求或修改业务数据库。进入后台时保存草稿。正式客户端不为设备发现启动局域网浏览、发布服务或请求本地网络权限。未来如交付跨设备同步，再按选定的连接方式设计恢复和游标处理。

## Shared
共享 OpenAPI、Event Schema、fixture、错误码、能力名、状态语义和产品文案键。不得强求共享 UI 组件代码。当前机器契约仍为草案；页面需要的操作只有在真实 OpenAPI/IPC 注册表出现时才算完成接口映射，见 [文档协同规则](../implementation/documentation-coordination.md)。

## Feature module
每个 feature 包含 Model/State、UseCase/Action、API adapter、View、Tests。依赖方向从 UI 指向 UseCase，不从 Domain 反向依赖 UI。
