# Avatar Appearance Studio

**Feature ID:** AVA-001  
**平台：** macOS 主编辑体验；iPhone 提供受限浏览、预览和选择入口。  
**状态：Proposed UI contract；ART-W07 提供独立可运行原型，Figma 视觉稿与生产接入待完成。**

## 1. 页面目标

管理同一角色的立绘、Live2D 模型、衣装、动作/表情映射和默认外观。页面编辑的是 Presentation Binding，不创建新角色，也不修改人格、记忆或关系。

## 2. 页面布局

- Character Header：角色名称、稳定身份摘要和当前状态。
- Preview Stage：当前模型/立绘预览、动作试播、表情预览；显示当前 active binding。
- Outfit Library：已安装衣装、缩略图、资源版本、兼容性和许可摘要。
- Asset Details：作者、来源、许可、内容分级、平台兼容性、依赖和文件完整性。
- Mapping Editor：语义动作、表情、口型和 hit area 映射；不直接暴露 Cubism 原始参数作为普通用户必填项。
- Fallback Settings：默认立绘、静态姿态、缺失动作替代和 Reduce Motion。
- Actions：试穿、应用、恢复默认、导入、卸载（存在引用时先解除绑定）。

## 3. 试穿与应用

试穿仅在 Preview Stage 建立临时 generation，不写入 Active Binding。用户点击应用后：
1. Core 创建 pending selection；
2. Asset Manager 检查资源存在、许可、渠道和兼容性；
3. Renderer 加载并报告首帧；
4. Core 验证 generation 仍为最新；
5. 成功后提交 Active Binding；
6. 失败时保留旧绑定并说明原因。

## 4. 页面状态

Empty：未安装 Live2D 时显示默认立绘/头像和导入入口。  
Loading：显示当前加载资源与进度。  
Previewing：临时预览，不影响当前桌宠。  
Applying：新资源加载中，旧资源仍保持可见。  
Applied：仅在 Core receipt 成功后显示已应用。  
Unsupported：平台或模型不支持该动作/衣装。  
Missing Asset：显示缺失资源及重新定位入口。  
Rights Restricted：资源许可/渠道不允许当前操作。  
Failed：保留旧资源，可重试或恢复默认。

## 5. 用户操作

用户可固定默认衣装、手动换装、预览动作、恢复默认、隐藏特定衣装、查看许可和卸载不再使用的资源。自动按时间/情境换装不作为首发默认行为，是否支持留待后续决策。

## 6. 验收

预览不改变 Active Binding；换装成功后 character_id 不变；加载失败保留旧衣装；许可不适用时禁止应用/导出；动作缺失有 fallback；卸载有引用的资源时提示先解除引用。

## 7. 美术与视觉稿交接

下列是本页后续视觉稿要求，与[角色美术](../../art-direction/README.md)共同评审：

- 资源卡片区分 Q 版、半身/全身立绘、序列帧和 Live2D，按实际能力显示可预览动作；“八款形象”不标成“八套 Live2D”。
- 预览提供实际桌面尺寸与放大检查，支持浅色、深色和合成桌面背景。脚底线和裁切参考仅用于制作检查视图。
- 试穿时让用户看清“正在预览”与“当前使用”的区别；新资源应用成功后再更新当前缩略图。
- Q 版全身与半身表情的展示方式按[Q 版规范](../../art-direction/chibi-design.md)评审；切换示例同时提供静止/减少动态版本。
- 衣装卡片沿用同角色识别点，预览前后保持可比的大小和位置；独立饰品拼装不作为本页已有能力展示。
- 空资源、缺动作和失败回退使用同一角色可用的静态替代；有条件时保持上一成功外观。

Figma/原型须附资源版本、实际尺寸对照和 [ART-QA](../../art-direction/asset-quality-standard.md)记录。角色色板属于美术方案；应用控件的颜色、字体与间距继续由设计系统管理。

## 8. ART-W07 可运行原型

入口为 [`studio-preview.html`](../../../spikes/avatar/art-preview/studio-preview.html)，见[制作brief](../../art-direction/appearance-studio-production-brief.md)及[执行记录](../../quality/appearance-studio-prototype-r01-2026-11-27.md)。本轮用C03基础装的实际能力核对页面关系；全身/半身是显示形态，其他衣装和Live2D未提供。默认空舞台，导入已验收单图仅开放E02；完整W06样本开放16路表情与一次R02完整轮。

原型将“正在预览”与“当前使用（演示）”分开。演示首帧后仍显示等待确认，只有匹配当前请求的演示确认才能更新当前使用；失败、取消与迟到回执保留旧确认。状态面板可重现缺图、不支持和许可受限。它不连接Core或写Active Binding，也不修改本页Proposed状态。角色创建和档案编辑已随 AVA-A10 / PR #102 合入主线。窄屏原型检查不计iPhone实机验收。
