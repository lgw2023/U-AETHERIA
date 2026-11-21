# Portable Export / Import 格式提案

**状态：Proposed；首版格式版本与可携带数据类别待产品确认。**

## 1. 目标与边界

定义角色在设备间迁移、备份恢复和创建副本时可验证的文件格式。它不是云同步协议，也不代表 Windows 是正式运行平台。通用数据导入与平台原生应用支持必须分开表述。

## 2. 导出类型

| 类型 | 默认内容 | 默认排除 |
|---|---|---|
| Character Card | 用户选中的基础身份、人设初始设定、允许分发的资源引用 | 私人经历、关系、承诺、权限、凭据 |
| Personal Archive | 用户明确选择的对话、记忆、人格版本、关系历史、承诺和资源 | Provider 凭据、OS 权限、活动中的工具调用 |
| Full Backup | 恢复本地 Owner/Character 数据所需的一致性数据库快照、资源清单、删除水位 | 平台密钥、Keychain 内容、系统授权状态 |

导出前必须展示数据类别、条目数量、资源大小、缺失资源、敏感等级和目标文件位置。不得默认包含原始截图、录音或 intimate 数据。

## 3. Package Layout（提议）

    uaetheria-export/
      manifest.json
      owner/owner.json
      characters/<character_id>/
        character.json
        persona-versions.jsonl
        conversations.jsonl
        memories.jsonl
        relationships.jsonl
        experiences.jsonl
        commitments.jsonl
        permissions-summary.json
      assets/<sha256>.<ext>
      tombstones/tombstones.jsonl
      checksums/sha256sums.txt

实际格式可以采用 ZIP 容器；路径必须是相对路径，导入器不得信任 manifest 提供的任意文件系统路径。

## 4. Manifest 最小字段

- format_id：固定为 uaetheria.portable-export
- format_version：独立语义版本
- export_id、created_at、exporter_app_version
- export_kind：character_card / personal_archive / full_backup
- source_instance_id（适用时）
- owner_scope 与 character_ids
- included_categories / excluded_categories
- assets：相对路径、大小、媒体类型、SHA-256、许可和内容标签
- schema_versions：各数据类别版本
- tombstone_watermark
- encryption：是否加密、算法标识和 KDF 参数（具体方案另经安全评审）

## 5. 导入流程

Preview → Validate Manifest → Verify Checksums → Validate Schema → Scan Paths/Files → Resolve Identity Mapping → Review Missing Assets/Rights → Stage → Apply Migrations → Verify Invariants → Commit Import。

- 默认先导入暂存目录，不直接写入当前库。
- 用户选择更新现有角色或创建副本；名称相同不自动合并。
- 更新现有角色必须显示版本冲突和将被修改的字段。
- 创建副本生成新 character_id。权限、Pairing、凭据和活动执行状态始终重新建立，不因勾选“全部数据”而复制。私人经历/关系仅在用户对该类别明确选择且产品策略允许时迁移，并重新映射主体与 scope；默认角色卡不包含这些数据。
- OS 权限、Provider 凭据和设备配对在目标设备重新建立。
- tombstone 与权限撤回水位优先于导入的旧数据。
- 缺失资源允许跳过或重新定位，不得删除角色历史。

## 6. 安全与隐私

导入文件视为不可信输入。限制压缩展开大小、文件数、路径深度和允许的媒体类型；拒绝路径穿越、符号链接逃逸、重复路径和恶意压缩。加密文件在解密前不进入媒体解析器。用户可预览并选择数据类别。

## 7. 版本兼容

每个数据类别独立带 schema_version。新版本导入旧格式必须有迁移器；未知必需字段拒绝导入，未知可选字段可保留或忽略并报告。导入器不得静默丢弃无法映射的私密数据。

## 8. 验收

重复导入同一 export_id 不产生重复记录；同名角色不会自动合并；创建副本生成新 ID；删除水位阻止旧记录复活；校验失败不改变现有数据库；缺失模型资源不破坏角色历史；导入报告可列出成功、跳过、冲突和隔离项目。
