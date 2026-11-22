# Avatar Appearance Studio

**Feature ID:** AVA-001  
**平台：** macOS 主编辑体验；iPhone 提供受限浏览、预览和选择入口。  
**状态：Proposed UI contract；Figma 视觉稿待完成。**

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
