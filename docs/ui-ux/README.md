# UI/UX 设计规范

本目录定义信息架构、导航、页面行为、交互状态和设计系统。当前内容是可供产品/设计评审的基线，不是最终视觉稿。页面结构应先用低保真线框验证，再在 Figma 或实现中固化。

- [信息架构](information-architecture.md)
- [页面级 UI 规格](screens/README.md)
- [Avatar 体验设计](../product/avatar-experience.md)
- [宠物外观与角色美术](../art-direction/README.md)
- [Avatar 资源社区政策](../product/avatar-asset-community-policy.md)
- [P0 页面与用户流程覆盖矩阵](p0-screen-coverage.md)
- [UI/UX 设计评审检查表](design-review-checklist.md)
- [组件级交互契约](component-contracts.md)
- [Figma 设计交付规范](design-handoff.md)
- [设计系统](design-system.md)
- [交互状态](interaction-states.md)
- [陪伴交互端到端流程](companion-interaction-flows.md)
- [成人内容设置 UI](adult-content-settings.md)（仅适用渠道）
- [macOS 交互规范](macos/README.md)
- [iOS 交互规范](ios/README.md)
- [核心用户流程](user-flows/README.md)

## 文档协同

功能范围/优先级由 [Feature Catalog](../product/feature-catalog.md) 定义；业务语义由对应领域规格定义；现有接口按 [API/IPC/Event 映射](../architecture/e2e-api-ipc-event-map.md) 核对。页面和组件只映射这些定义，未映射操作记录缺口，跨域变更按 [文档协同规则](../implementation/documentation-coordination.md) 联动更新。

## 设计原则

角色表现优先但不遮挡工作；聊天是完整交互入口；复杂认知数据可审阅但不强制游戏化；权限说明具体到数据用途；离线、等待和失败必须有清晰状态；动效不能成为唯一信息渠道。

## 交付状态

当前页面文档为低保真产品规格；尚无正式 Figma 视觉稿。Figma 文件建立后，每个页面需记录 Feature ID、Figma Page/Frame、设计状态和实现版本。组件行为以 component-contracts.md 为基线，视觉 Token 以批准后的设计 Token 文件为准。
