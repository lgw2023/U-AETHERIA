# Frontend Architecture

## macOS
Electron Main 负责应用生命周期、安全 IPC 和原生 helper 管理；Renderer 负责视图与 Live2D；所有业务写入通过 Companion API/Core application use case。Preload 暴露最小白名单 API，不暴露 Node、任意文件读写或通用命令执行。

## iOS
SwiftUI View → ViewModel/Feature Store → API Client / Local Cache。View 不直接执行网络请求或修改业务数据库。后台进入挂起状态时保存草稿和同步 cursor，恢复后重新协商 host。

## Shared
共享 OpenAPI、Event Schema、fixture、错误码、能力名、状态语义和产品文案键。不得强求共享 UI 组件代码。

## Feature module
每个 feature 包含 Model/State、UseCase/Action、API adapter、View、Tests。依赖方向从 UI 指向 UseCase，不从 Domain 反向依赖 UI。
