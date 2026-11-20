# Domain Model 约束

- Entity 使用稳定 ID；显示名不是主键。
- 版本化聚合使用 version + expected_version。
- Domain Event 描述已发生事实；Command 表示请求；Candidate 表示待评估建议；Receipt 表示实际执行/展示结果。
- 模型输出视为不可信输入，必须校验 schema、目标角色、权限、证据和范围。
- 时间使用 UTC instant；日历重复规则另存 IANA timezone。
- 关系和记忆都带 subject/visibility scope；Owner/Character 归属必须受数据库约束。
- UI projection 可以缓存，不可反向成为业务事实。
