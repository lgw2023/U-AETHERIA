# macOS 独立包的 SQLite 兼容性

部分 SQLite 3.51.0 构建会在普通事实召回的 `LEFT JOIN` 中拒绝行值比较，报错 `ON clause references tables to its right`。`FACT_GATE` 将接收方、凭据绑定和权限版本拆为同一 `ON` 子句内的三个等值条件，保留手动事实的召回路径。可运行 `python3 -m unittest m0.tests.test_natural_recall`，验证辅助事实授权匹配时可召回，任一字段不匹配时拒绝召回。
