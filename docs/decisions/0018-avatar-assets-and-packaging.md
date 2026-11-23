# ADR-0018 角色资源包、衣装映射与资产生命周期

**状态：提议。** Live2D 优先与 YUI 三套衣装验收顺序已确认；资源包格式、签名和公开模型待验证。依赖 ADR-0005、0007、0008、0012。

## 决策问题

模型、衣装、表情、动作、语音和缩略图有不同许可、版本和兼容性。直接把资源路径写进角色卡，会使换目录、升级、异机恢复和资源删除破坏角色身份。

## 提议

采用独立 Asset Package Manifest。角色保存稳定 asset/package ID 与当前绑定；资源包保存文件清单、哈希、许可和能力声明。运行时通过资源管理器解析资源，不接受模型输出的任意文件路径。

### Manifest 必需字段

| 字段 | 含义 |
|---|---|
| package_id / package_version | 资源包稳定身份和语义版本 |
| author / source | 作者、来源、固定提交或购买渠道 |
| license_expression / license_files | 许可表达式与随包许可文件 |
| redistribution | 禁止、允许或附条件分发 |
| entrypoints | Live2D model3.json、纹理、动作和表情入口 |
| capabilities | 可用动作、表情、口型、参数和衣装槽 |
| compatibility | Cubism/渲染适配器版本范围 |
| files | 相对路径、大小、SHA-256、媒体类型 |
| dependencies | 依赖包和版本约束 |

安装先解压到临时目录，校验路径、文件摘要、声明入口和许可信息，再原子切换。拒绝绝对路径、符号链接逃逸和 .. 穿越。未通过校验的包不得加载。

### 衣装和动作映射

角色外观由 character_id、package_id、outfit_id 与表现映射组成。每套衣装声明动作/表情支持情况及 fallback。语义动作来自 Core，不允许 LLM 直接指定任意文件或 Cubism 参数。换装沿 ADR-0005 的加载代次与首帧确认机制执行。

资源缺失时角色身份和历史仍可读取；删除资源前检查引用，删除资源不得删除角色记忆。缓存可重建，用户导入资源不随应用升级覆盖。

### 本机资源与可分发资源

- 本机 YUI Origin、Lolita、Sister 只用于获准的本机测试，不默认进入仓库、CI artifact 或公开安装包。
- 公开版仅打包许可清楚且覆盖目标分发渠道的模型、动作、声音和字体。
- 代码许可不能推导美术、Cubism SDK 或语音模型许可。
- 角色导出分别提供“角色卡”“角色卡 + 可分发资源”“完整个人档案”，并列出缺失和不可携带资源。

## 验证与重审

制作合成资源包和本机 YUI 测试包。验证损坏哈希、路径穿越、缺失动作/纹理、重复安装、升级回滚、引用计数、异机重新定位和卸载。检查 CI、安装包和公开仓库中不存在未授权本机资产。


## 实施规格映射

- [AVA-001](../product/feature-specifications/AVA-001-avatar.md)
- [资源包贡献规范](../community/asset-contribution.md)
- [换装用户流程](../ui-ux/user-flows/avatar-outfit.md)

### 本机包原型

Manifest v1、不可变版本、首帧确认、禁用和卸载已在私有表现缓存验证。公开源码清单与本机模型目录独立。签名、公开资产与 Manifest/DB 正式权威仍由 OD-012 决定。[M2.0 双端实测](../implementation/m20-live2d-renderer.md)
