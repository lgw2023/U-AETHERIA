# Numbered Migrations

生产迁移采用不可变、按序编号的 SQL migration。草案 schema 不是 migration。每个 migration 附：
- 变更说明与关联 ADR；
- from/to schema version；
- 数据回填和冲突隔离规则；
- 索引/触发器变更；
- 备份和恢复路径；
- 兼容窗口；
- 自动化升级、重复运行和故障注入测试。

迁移一旦发布不得原地编辑；修复通过新的 forward migration。

## M2.2 本机 L1 预览

运行库 [007.sql](../../../aetheria_m0/migrations/007.sql) 在原 v6 文件中迁移至 v7，仅新增安装身份、采集 grant、用户规则及幂等回执。历史表不回填。DDL、外键检查与 user_version 同事务提交，故障回滚到 v6。升级前停 Host 并保存一致备份。v6 程序拒绝打开 v7；回退旧程序使用升级前备份，保留 v7 以核对升级后的用户选择。 [M2.2 工程记录](../../implementation/m22-macos-perception.md)
