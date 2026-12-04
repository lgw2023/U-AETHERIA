# AVA-A30 自然中文记忆发现与规则升级

A30 从 A29 合并提交 `74aca7bdffda36235615adaf8c5f17e43e800b27` 开发。发现器在 Store 完成回合的事务中识别整句，返回主体类别和主题。新增语法覆盖点单、实际天气条件、食物搭配、书店选书、当前阅读意向、阅读回复的习惯、工作日范围和有地点的作息。选段和提取结果继续由 A25 校验。

`whole-owner-zh-2` 进入 continuous 用途的接收方和规则绑定摘要。恢复时核对摘要，停用旧授权。用户从持续认知窗口重新核对累计上限和期限。机会保留原来源、规则和授权 ID，新授权从核对时的历史序号之后生效。累计准入和发送次数按 Owner 与角色读取全部历史授权。

## 样本与复验

历史输入从 A28 的六条基础事实、十二条自然事实、四条角色观察和六条干扰原样读取。开发样本共 36 条，每个主题各三正三负。独立保留样本共 24 条，每个主题各两正两负。实现者依据原句标注开发样本，另一 AI 代理独立准备保留样本并复核标签。保留集于 2026-12-04 14:12:59（北京时间）登记 SHA-256 `4a859d97ddd36f76448c09978aec2f5c565bf3dc2c77045c1263d1d268c9c73b`。首测发现 3/12 条本人事实，误发现 0/12。这批题转入回归集后补充了点单、配菜、书架、回复结构和作息的组合表达。第二位独立代理在修订前于 14:19:14 登记了新一批 24 条样本，SHA-256 为 `24ce4d9f55796cda7386be1a40414cceb12ba50f551ca581e5141a88d031d2cc`。两批保留集和开发集均使用 AI 辅助标注。各分区单独计算发现数、误发现、错主体或主题，以及已发现条目的原文保留数。最终实测回执见 Issue #239 对应的 PR 和交付附件。

在本机 Python 3.12 环境执行以下命令。`OUT` 是仓库外的证据目录，`DSH` 指向项目锁定的入口，`A29` 指向已核验 A29 安装包的 `Contents/Resources/runtime`，`HOLDOUT` 指向已登记的样本文件。原生专项使用合成素材和独立的本机 Messages 接收器。

```sh
export PYTHONPATH="$PWD:$PWD/spikes/avatar:$PWD/spikes/avatar/pet"
python3 -Bm unittest m0.tests.test_continuous_memory
python3 -Bm m0.tests.continuous_discovery_coverage --output "$OUT/historical.json"
python3 -Bm m0.tests.continuous_discovery_coverage --cases m0/tests/fixtures/continuous_discovery_dev.json --output "$OUT/dev.json"
python3 -Bm m0.tests.continuous_discovery_coverage --cases "$HOLDOUT" --output "$OUT/holdout.json"
python3 -Bm m0.tests.continuous_rules_upgrade --a29-runtime "$A29" --dsh "$DSH" --output "$OUT/upgrade.json"
python3 -B spikes/avatar/pet/continuous_discovery_acceptance.py --dsh "$DSH" --output "$OUT/native"
```

升级专项使用两个版本依次启动真实 Host。旧版本生成授权、已用次数和未处理机会，新版本从同一数据库恢复。原生专项使用两份独立的合成资料分别验证带条件的饮品事实和当前阅读意向。接收端逐次核对提取正文、三种记忆状态下的普通聊天请求，以及对应回合的 Cognitive Manifest。默认在第二份资料上连续常驻 1800 秒。
