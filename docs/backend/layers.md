# Backend 分层架构

## Domain
定义 Character、Memory、Persona、Relationship、Emotion、Consent、Goal、Turn 等实体和业务规则。不得依赖 FastAPI、SQLite、DSH SDK 或 UI 框架。

## Application
编排 use cases：CreateTurn、CorrectMemory、ForgetMemory、EvolvePersona、PairDevice、SyncEvents、EvaluateProactive、InstallAsset。负责授权、幂等、事务边界和事件发布。

## Infrastructure
SQLite Repository、Outbox、Event Inbox、全文检索、向量索引、文件存储、系统 Keychain bridge、DSH Adapter、Perception Provider、Voice Provider。

## Interface
REST、WebSocket、桌面 IPC 和内部 CLI。所有入口调用同一 Application Use Case，不复制业务规则。

## 进程
首版 Core 采用模块化单体。DSH 独立进程；Perception Helper 是否独立由平台权限和故障隔离验证决定。不要按逻辑类名机械拆进程。
