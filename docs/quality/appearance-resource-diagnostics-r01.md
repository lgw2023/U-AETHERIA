# 外观资源详情与只读诊断 R01

普通 macOS 桌宠的「外观管理 → 资源详情…」随当前卡片显示组件、原因与修复入口。静态 PNG 用原文件 SHA-256，表情、动作分别列 canonical spec 和本机 plist SHA-256。文件修改时间与检查时间分别记录。来源仅显示安装账本、包、精选索引和逐件来源登记可支持的字段。[普通操作](../../spikes/avatar/pet/README.md#资源详情与本机检查) · [本机实现](../specifications/asset-pipeline.md#macos-外观资源详情-r01)

本机专项使用独立签名应用、已登记原件的隔离副本及本地 Core。健康样本的基础装四件安装文件合计 39,643,215 字节，工作装 18,822,535 字节。DeepSeek 按路径去重，检查 24 件登记原件及 1 份共同精选索引。来源容器大小取自归档登记。启动后移走隔离表情板可观察到八种表情仍已加载、磁盘表情板缺失，恢复文件后显示原有手选表情。

| 专项 | 证据根中的位置 |
| --- | --- |
| 三卡实窗、技术字段、缓存时间、未绑定与断连、复制与保存取消 | `ordinary/` 下的窗口 PNG、诊断 JSON、摘要与 UI 记录 |
| 缺件、依赖、原图错摘要、坏 plist、超限、不可读、可选来源字段 | `special/` 下逐场景 JSON |
| 文件身份、实测摘要、动作 revision、发布中与发布后结果 | `special/identity.json`、`publishing.json`、`post-publish.json` |
| 每卡小缓存、重复检查、窗口退场与实测并发 | `special/cache.json`、`probe/`、`exit-active/result.json` |
| 当前动作、手选与会话跟随 | `ordinary/`、`follow/` |
| 构建来源、最终四组门禁、退出、失败复测与合并树 | `delivery.json`、`attempts.json`、`merge-proof.json` |

证据根为 `/Volumes/SSD1/u-aetheria-evidence/appearance-resource-diagnostics-r01/`。本轮范围限于 macOS 普通桌宠；跨平台资源库契约沿用原状态。新增原画、真实外部 Provider 请求及新增 1800 秒常驻均为 0。最终受测提交、实测时长及各组回执见交付索引与 PR。[机器记录](appearance-resource-diagnostics-r01.json) · [Issue #188](https://github.com/lgw2023/U-AETHERIA/issues/188)
