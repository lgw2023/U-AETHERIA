# 部署拓扑

## 首版

Mac 是本地服务主机。Companion Core、SQLite、Perception、DSH 和 API listener 均运行在 Mac。iPhone 通过显式配对和加密局域网连接使用 Core。

    iPhone App
       | paired secure API
       v
    macOS Host
      |-- Companion Core (authoritative)
      |-- SQLite + asset store
      |-- DSH Runtime (isolated profile)
      |-- Perception providers
      |-- REST / WebSocket API

首版不部署云端 Core、公共 Relay 或托管数据库。Mac 关闭时 iPhone 离线模式见 ADR-0023。

## 部署原则

- 数据目录与应用程序目录分离。
- 角色数据不放入 Git 仓库或应用安装目录。
- DSH profile 与用户工作 DSH 隔离。
- 网络服务默认仅对配对设备开放。
- 每个组件独立健康状态。
- 更新前备份，恢复前核对删除标记。
- 公开发行不包含本机私有模型或用户数据。
