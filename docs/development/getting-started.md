# Getting Started

## 目标
贡献者在不配置真实模型凭据、不授予屏幕/麦克风权限的情况下，可以运行 Core、模拟 DSH、模拟 Perception 并执行契约/领域测试。

## 前置工具
最终版本由 M0 工程骨架锁定：Node/pnpm、Python/uv、Xcode/Swift、SQLite、Git。最低版本待工具链 Spike 决定。

## 当前仓库检查

按[本地验收说明](../delivery/ci-cd.md)准备工具，从仓库根运行 `python3 scripts/local_checks.py`。

## 未来应用工程上手路径（M0/D7 建立后）
1. Fork 并克隆仓库。
2. 阅读 README、架构总览、贡献指南和相关 ADR。
3. 复制 example config，不填写真实密钥。
4. 启动 SQLite 测试库与 Mock DSH。
5. 启动 Companion Core。
6. 运行 OpenAPI/JSON Schema/SQL 检查。
7. 启动 macOS Renderer 或 iOS Preview/Simulator（工程建立后）。
8. 运行 unit、integration 和 contract tests。

## 重要
已实现的 Host/Core、夹具与本机集成命令见 [M0 指南](../../m0/README.md)。
