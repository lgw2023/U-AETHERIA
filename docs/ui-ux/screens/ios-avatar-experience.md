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

可显示已缓存的角色摘要和本地资源；缺失资源使用静态占位。用户离线选择可保存为本地预览/草稿（pending_local）；能否作为命令排队由 [OD-026](../../implementation/open-decisions.md#od-026) 决定。Mac Core 完成获准命令并确认后才更新权威 Active Binding。不同步状态不得显示为已成功应用。

## 5. 无障碍

VoiceOver 可读取角色名称、当前状态和可操作控件；触控目标不依赖 Live2D hit area；Dynamic Type 不被模型画面遮挡；Reduce Motion 可切换静态立绘。

## 6. 验收

后台/锁屏不承诺动画持续；前台恢复使用最新 generation；离线选择明确标记 pending_local；资源不兼容有静态替代；VoiceOver/Reduce Motion 不依赖模型参数。

## 7. IOS-02 实验切片

[实现与验收入口](../../../clients/ios/renderer/README.md)接入现有 Spike B Web 候选。首帧由实际非透明画布或解码图片确认，Swift 宿主核对当前代次与前台可见性；切页/后台/清理销毁旧宿主，恢复时创建新代次。静态策略覆盖用户停止、减少动态、低电量和热压力，失败提供显式重试。

当前桥仅服务本机 iPhone Simulator 的 Debug 版本；Release/真机不读取连接参数。模型与原画来源分别标识，不将合成几何图认作角色，也不将本地显示回执认作 Mac 权威 Active Binding。实际 WKWebView、界面和资源通过范围由 Issue #166 对应 PR 的最终提交证据登记。

## 8. 本机静态外观

陪伴页在默认 Release 入口提供系统照片单选，未开始 Mock 和离线时同样可用。图片以展示比例静态显示，默认只在本次运行中预览。用户点「保存为本机外观」后，下次启动会直接恢复该图片。临时替换时说明此前保存的图片仍会恢复，再次保存才能替换它；取消和选图失败保留上一张图。空态、恢复失败与受保护的数据暂不可用各有提示。

「清除图片」、「清除本机预览数据」、「模拟撤销」及「重置预览」均隐藏内存图片并删除持久副本，删除失败时保留重试入口。进入后台取消未完成读取与解码，回到陪伴页继续显示已确认的图片。图像有独立的辅助功能标签，状态和操作按字号换行，图片本身无动画。

该图片仅用于这台设备的外观预览。正式角色沿用既定 DeepSeek 蓝色大肥鱼方向，发行包遵守逐件素材许可。IOS-02 是 Debug Simulator 的渲染实验，IOS-14 是 Debug Simulator 的 Core 工作区。跨设备角色绑定及生产同步暂缓。详见[客户端运行说明](../../../clients/ios/README.md#本机静态外观)和[素材授权审计](../../quality/avatar-workshop-asset-rights-audit-2026-11-24.md)。
