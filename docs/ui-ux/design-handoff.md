# UI/UX 设计交付与 Figma Handoff

**状态：Proposed；当前仓库没有正式 Figma 文件，本文定义后续交付要求。**

## 1. 设计文件结构

建议建立单一官方 Figma Design 文件，按 Pages 分区：
- 00 Cover & Change Log
- 01 Foundations / Tokens
- 02 Components
- 03 macOS Desktop
- 04 iPhone Client
- 05 Flows & Prototypes
- 06 Accessibility
- 07 Deprecated

设计稿须标注状态：Exploration、Review、Approved、Implemented、Deprecated。

## 2. 页面交付内容

每个页面至少提供：
- 页面目标和所属 Feature IDs
- macOS/iOS 画板尺寸及响应式规则
- 默认、空、加载、错误、离线、权限拒绝、冲突状态
- 导航和返回行为
- 键盘/触摸/鼠标交互
- 数据来源与 API operation
- 组件实例而非重复绘制的孤立元素
- 无障碍标注
- 原型连接与关键交互说明

## 3. Design Tokens

颜色、字体、间距、圆角、阴影、层级和动效使用语义 Token。Token 命名不得绑定某一页面。代码侧 Token 导出格式和 Figma Variables 同步方式在进入 D7 的 M0 工程骨架阶段确定；当前 D0–D5 先完成定义与交付关系，见 [文档路线图](../implementation/documentation-roadmap.md)。

## 4. Handoff

每次交付记录：
- Figma 文件 URL、Page/Frame 名称、版本或更新时间
- 对应 Feature ID、PRD、API 和验收矩阵
- 新增/修改组件清单
- 状态差异和动效说明
- 图标/字体/插画/角色资源来源与许可
- 未解决设计问题

实现偏差必须回写设计记录或注明经批准的实现差异。

## 5. 评审门槛

Approved 之前完成：产品流程评审、平台交互评审、无障碍检查、权限/隐私文案检查和开发可行性评审。视觉稿通过不代表功能验收通过。Figma 的设计状态只适用于该设计产物，不替代 API/数据库的契约状态或测试结果；跨产物状态与变更联动遵循 [文档协同规则](../implementation/documentation-coordination.md)。
