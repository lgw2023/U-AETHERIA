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

入口为 [`studio-preview.html`](../../../spikes/avatar/art-preview/studio-preview.html)。#101 / PR #103 的 R01 已验收，见[原制作 brief](../../art-direction/appearance-studio-production-brief.md)及[执行记录](../../quality/appearance-studio-prototype-r01-2026-11-27.md)。R01 以 C03 基础装核对页面关系：默认空舞台，导入已登记单图仅开放 E02；完整 W06 样本开放全身/半身八表情及一次 R02 完整轮。全身/半身是显示形态，Live2D 仍未提供。

原型将“正在预览”与“当前使用（演示）”分开。演示首帧后仍显示等待确认，只有匹配当前请求的演示确认才能更新当前使用；失败、取消与迟到回执保留旧确认。状态面板可重现缺图、不支持和许可受限。它不连接Core或写Active Binding，也不修改本页Proposed状态。角色创建和档案编辑已随 AVA-A10 / PR #102 合入主线。窄屏原型检查不计iPhone实机验收。

### 8.1 工作装样本

[Issue #131](https://github.com/lgw2023/U-AETHERIA/issues/131) 在同一独立原型中加入工作装卡片与四姿势选择，读取 #128 / PR #129 已验收的工作装样本。R03 在工作装下按动作分别保留两种样本和导入状态。选择样本只改变预览，尚未导入的卡片提供对应导入说明。原件网页专项与最终门禁按[本轮记录](../../quality/appearance-studio-work-closing-r02-2026-11-28.md)登记，制作与复现见[R02 brief](../../art-direction/appearance-studio-work-closing-production-brief.md)和[本机任务](../../art-direction/prompts/appearance-studio-work-closing-local-codex-2026-11-28.md)。

| 已导入资源 | 原型可预览能力 | 演示应用首帧 |
|---|---|---|
| C03 已登记单图 | 全身 E02 | 全身 E02 |
| C03 完整样本 | 全身/半身八表情，R02 完整轮 | 全身 E02 |
| 工作装合书样本 | 全身 WP01、WP04、WP05、WP03，1200 ms 单次合书 | WP01 |
| 工作装合书至空手样本 | 十四个全身姿势，2820 ms 单次完整动作 | W01 |

四姿势合书样本普通入选与 Stop 为 WP01，完成及活动减少动态为 WP03；有效减少动态已开时，导入或卡片入选预览以 WP03 静态进入。四图仍可静态手选，隐藏取消并保留当时图，恢复不续播。工作装不显示可用的半身、八表情或完整取放书能力。

Apply 的演示首帧固定如表，与当前手选姿势和减少动态入选图分开。请求绑定本次衣装、来源、首帧与代次；首帧到达后仍等待确认。切卡或新导入取消旧待确认请求，失败和迟到回执保留旧确认；同 profile 替换只在新包验证、解码完整后提交，仍被旧确认引用的图源继续保留。清空、真实重载和关页释放本页导入与播放资源。两套衣装的这些状态均属于独立原型演示，本页第 1–7 节的生产 Proposed UI contract 保持原状态。

十四姿势样本导入后以空手 W01 进入预览。播放从 WP01 开始，WP03 闭书保持到 1200 ms 后直接进入 WP06。W01 在末段保持 360 ms，随后完成。停止与活动减少动态均回到 W01。静态手选、隐藏冻结及来源替换沿用工作室规则。导出保留两份来源索引的路径和摘要。[R03 brief](../../art-direction/appearance-studio-work-close-putdown-brief.md) · [原件验收](../../quality/appearance-studio-work-close-putdown-r03.md)

## 9. 本机桌宠静态应用 R01

当前 Mac 的 PetWindow 连接 Core 角色后，右键桌宠或通过菜单栏鱼形图标打开「栖光外观」。预览、应用和安装或修复均可按衣装选择。预览保留 Core 当前项，取消返回上一成功图。窗口成功绘制且 Core 提交后，「当前使用」显示基础装 E02 或工作装 W01。缺件时可选择已验样本重新安装，再恢复已确认衣装。运行入口、隔离资料与重开步骤见[桌宠说明](../../../spikes/avatar/pet/README.md#栖光静态外观绑定-r01)。

## 10. macOS 原生管理窗口 R01

桌宠右键和菜单栏鱼形图标共用「栖光外观 → 外观管理…」。每个 Renderer 有一个管理入口。窗口并列呈现 Core 当前使用、桌宠当前画面、表现模式及生效情况。卡片按本机包的核验结果显示尚未检查、已安装、未安装或损坏。每项能力给出自己的安装、使用条件和恢复操作。

卡片选择仅供浏览。「在桌宠中预览」使用实际 PetWindow，缩略图独立加载。应用等待该窗口的可见首帧和匹配的 Core 确认。关窗按角色、会话绑定代次和请求归属撤销尚在进行的本面板操作。已提交的衣装、已经显示的手选表情以及正在播放的动作遵循原有桌宠生命周期。

基础装提供八种全身表情和 8360 ms 取放书动作，工作装提供 2820 ms 合书至空手。自动跟随、暂停及减少动态沿用现有桌宠策略。独立预览舞台、多背景制作检查与完整工作室继续按前述原型和设计状态记录。[操作与本机验证](../../quality/qiguang-appearance-manager-r01.md)
