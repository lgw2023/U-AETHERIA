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
