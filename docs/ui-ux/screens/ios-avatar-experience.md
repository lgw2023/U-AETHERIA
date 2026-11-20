# iOS Avatar Experience

**Feature ID:** AVA-001  
**状态：Proposed UI contract；以 iPhone 前台能力为边界。**

## 1. 目标

在 iPhone 上提供角色视觉身份、聊天伴随表现、轻量触控反馈和资源选择。iPhone 是配对客户端，不承诺后台常驻桌宠或持续 Live2D 动画。

## 2. 页面区域

- Character Header：当前角色名称、在线/离线和同步状态。
- Avatar Stage：前台 Live2D 或静态立绘；提供 Reduce Motion 和低资源模式。
- Chat Entry：进入同一角色的聊天历史。
- Outfit Preview：浏览本地已安装且平台兼容的衣装，显示缺失/不兼容状态。
- Interaction Controls：可选的轻触反馈、静止/恢复动作。
- Sync Banner：显示 Mac Host 离线、最后同步时间和本地草稿状态。

## 3. 前后台行为

App 进入后台或锁屏时停止非必要动画和播放；不得承诺角色持续观察、主动搭话或后台实时渲染。回到前台时重新获取当前 presentation generation 和角色状态，不恢复已过期动作/口型。

## 4. 离线行为

可显示已缓存的角色摘要和本地资源；缺失资源使用静态占位。用户对外观的离线修改仅保存为 pending_local，Mac Core 确认后才更新权威 Active Binding。不同步状态不得显示为已成功应用。

## 5. 无障碍

VoiceOver 可读取角色名称、当前状态和可操作控件；触控目标不依赖 Live2D hit area；Dynamic Type 不被模型画面遮挡；Reduce Motion 可切换静态立绘。

## 6. 验收

后台/锁屏不承诺动画持续；前台恢复使用最新 generation；离线选择明确标记 pending_local；资源不兼容有静态替代；VoiceOver/Reduce Motion 不依赖模型参数。
