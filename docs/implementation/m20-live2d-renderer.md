# D7 M2.0 · Live2D Renderer & Asset Foundation

本文记录当时的试验输入与测量。2026-11-24 起默认形象改为 DeepSeek 蓝色大肥鱼，当前运行方式见[桌宠启动说明](../../spikes/avatar/pet/README.md)。

Spike B 在 Mac mini M4 上分别跑通官方 Cubism Native Core + MetalKit 与 WKWebView + PixiJS/Cubism。macOS 使用 SDK 自带 Hiyori 及本机三套 YUI；iOS 26.5 的 iPhone 17 Pro 模拟器使用同一份 Hiyori。两端均读取真实 MOC3 和纹理并验证非透明首帧。M2.1 macOS Pet Window 的工程接口可启动，建议优先使用已接通通道仲裁和 Mac Core 的 Web Adapter，继续保留 Native 对照。[运行命令](../../spikes/avatar/README.md) · [双端脱敏原始记录](../../spikes/avatar/evidence/spike-b-apple.json)

## 技术路线与许可清单

| 组件或资产 | 本轮输入 | 用途和授权边界 |
|---|---|---|
| Native | Founder 提供的 Cubism SDK for Native 5-r.5，Core API 返回 6.0.1，macOS arm64 与 iOS Simulator arm64 静态库 | 本机链接。库和头文件按 SHA-256 校验。仓库分发原创适配源码 |
| Web | WKWebView，PixiJS 7.4.3，display v0.5.0-ls-6，Cubism Web Core API 返回 5.1.0 | 复用本机固定脚本，PixiJS 标明 MIT。组合 loader 还要求先装入 Cubism 2 兼容脚本。四个摘要记录于运行器；组合包的生产供应链和许可仍待审核 |
| Hiyori Momose | SDK 完整文件引用闭包经摘要校验，两平台使用同一套输入 | Live2D 原创样本，使用原设计验证 SDK。样本著作权归 Live2D Inc. |
| YUI Origin / Lolita / Sister | 本机已获准的三个独立模型包 | 当前授权范围为本机 macOS 验证。iOS 输入、公开 Git、CI Artifact、公开安装包均排除 YUI |
| 公开夹具 | 临时生成的 JSON、合成 Adapter 和系统静态猫咪字形 | 本地自动检查 运行源码及合成数据。候选发行包中的外部模型清单当前为空 |

官方区分开发验证与发布许可。涉及 AI/Chatbot 和可导入模型的应用，在决定分发方式时须核对 Expandable Application 条款以及具体角色许可。公开发行还需确认发行主体、渠道、署名与模型授权。[SDK 发布许可](https://www.live2d.com/en/sdk/license/) · [Cubism Core 许可](https://docs.live2d.com/en/cubism-sdk-manual/cubism-core/) · [样本及角色条款](https://www.live2d.com/en/learn/sample/model-terms/)

## 双端计时与资源

macOS 26.5.1 arm64，Xcode 26.6 (17F113)，渲染目标 384 × 512。每套模型取 90 个连续帧间隔。Native 从装载开始计时，逐帧提交 Metal 命令，验证首帧 alpha 并提交显示。Web 包括异步模型装载、WebGL 像素读回、切入可见画布、刷新和绑定回执。两者均从包已校验、应用已启动时起计。每个表格单元来自一次完整前台运行，FPS 分位数按帧间隔的倒数计算。

| 平台/路径 | 模型 | 加载 / 首帧 ms | FPS P05 / P50 / P95 | 壳进程峰值 MiB | 壳 CPU % | Metal GPU ms P50 |
|---|---|---:|---:|---:|---:|---:|
| Mac metal | hiyori | 39 / 159 | 57.6 / 60.0 / 63.8 | 126.8 | 11.4 | 0.29 |
| Mac metal | yui-origin | 89 / 97 | 58.6 / 60.0 / 62.3 | 268.5 | 12.3 | 0.74 |
| Mac metal | yui-lolita | 103 / 121 | 57.5 / 60.0 / 63.3 | 319.5 | 9.6 | 0.45 |
| Mac metal | yui-sister | 64 / 72 | 57.0 / 60.0 / 63.9 | 319.5 | 10.6 | 0.40 |
| Mac web | hiyori | 76 / 186 | 58.8 / 58.8 / 62.5 | 94.4 | 5.0 | — |
| Mac web | yui-origin | 48 / 183 | 58.8 / 58.8 / 62.5 | 94.4 | 2.2 | — |
| Mac web | yui-lolita | 24 / 168 | 55.6 / 58.8 / 62.5 | 94.4 | 2.3 | — |
| Mac web | yui-sister | 24 / 183 | 58.8 / 58.8 / 62.5 | 94.4 | 2.4 | — |
| iPhone 模拟器 metal | hiyori | 90 / 190 | 57.9 / 60.0 / 62.3 | 179.5 | 8.8 | 0.19 |
| iPhone 模拟器 web | hiyori | 108 / 291 | 58.8 / 58.8 / 62.5 | 177.1 | 4.8 | — |

壳 CPU 取对应模型采样段的进程 CPU 秒数除以墙钟时间，100% 对应一个逻辑核。峰值为此进程自启动以来的 RSS 高水位。WebKit 内容及 GPU 服务在壳进程外运行，以下单列它们在该运行期间新出现的进程采样。其他应用同期启动服务可能影响归属，峰值也可能不同时出现。IORegistry GPU 为整台 Mac 的利用率，模拟器共用这块 GPU。

| 平台/路径 | 全程壳峰值 MiB | 新 WebKit 服务峰值 RSS MiB / CPU P50 | 整机 GPU P50 | 系统采样数 |
|---|---:|---:|---:|---:|
| mac metal | 319.5 | — | 8% | 16 |
| mac web | 94.4 | 583.0 / 25.7% | 8% | 100 |
| simulator metal | 213.5 | — | 19% | 5 |
| simulator web | 177.1 | 544.2 / 31.0% | 15% | 21 |

该负载下两条路径都可维持接近 60 FPS。Native 直接读取 Cubism 网格，试验绘制器支持参数曲线、二值 stencil 裁剪、常用混色和显式眨眼；完整 Framework 的物理、软边遮罩与新离屏混色还需评估。Web 路径已覆盖 SDK 动作结束、表情、自然眨眼、注视和口型取消，代价包括额外的内容及 GPU 进程。开发期间曾观察到桌面 Web 首帧等待约 56 秒，涉及可见性和调度，归因待复测。表中数据仅用于后端对照。长期驻留、能耗、热压力及不同机器的尾延迟仍需采样。

## 衣装与动作

| 衣装 | 入口 / MOC SHA-256 前缀 | 文件合计 | 动作文件数 / 表情名数 | 实际表现 |
|---|---|---:|---:|---|
| Origin | yui-origin.model3.json / 3c384bb88160 | 42,829,503 B | 40 / 26 | happy 完整结束，SDK 眼部开度经历闭合与睁开 |
| Lolita | yui-lolita.model3.json / 6e6a469eb63a | 18,102,223 B | 44 / 25 | happy 完整结束，可用表情与 Origin 的命名不同 |
| Sister | yui-sister.model3.json / 5d762e5f9c1c | 19,366,038 B | 32 / 37 | happy 完整结束，另有本机 listening 表情 |
| Hiyori | Hiyori.model3.json / 0323f5f377b9 | 4,923,918 B | 10 / 0 | 两端 Web 均完成动作，表情请求按能力降级 |

三套 YUI 共享试验 Character ID，每次换装选择一个新的模型包。各套均实测一个动作和一个已声明表情，未知动作组返回 unsupported。Web 在 SDK 的 beforeModelUpdate 回调采集眼部开度，眨眼测量先于显式动作和表情。能力目录记录完整声明与模型摘要；逐动作视觉校准仍属于后续衣装映射工作。

## 验收覆盖

| 要求 | 验证与观测 |
|---|---|
| 1、2 双端首帧 | Mac 四模型、模拟器 Hiyori。Metal blit 回读与 WebGL readPixels 均检出实际角色像素。模拟器 Native 另做 Hiyori 可见画面检查 |
| 3、4 角色与衣装身份 | 换装只更新表现缓存中同一 character 的资源绑定；合成测试覆盖切换角色时旧模型及迟到首帧的清理 |
| 5～7 并发、失败、迟到 | 双端 Web 暂停真实候选画布、先完成后发请求，再释放旧请求；旧 generation 返回 stale。注入真实资源准备后的首帧失败，原绑定和可见模型保留 |
| 8、9 能力与降级 | 缺失组返回 unsupported。Mac 使用独立无模型运行验证可见静态立绘及零画布 |
| 10、11、17 文字与崩溃 | 真实 Mac Host/Core/DSH、可暂停 Provider、真实 WKWebView。Core 发出关联回合来源的 speaking，文本模式口型未启用。SIGKILL Renderer 后原回合与下一回合完成；同一 Core 重新连接，Renderer 恢复已确认衣装及 idle |
| 12～14 用户控制 | 两端 Web 验证显式合成 playback_id 取消并清零口型；停止和 Reduce Motion 后帧计数保持；合成调度验证优先级、旧 playback 取消及低优先级待机抑制 |
| 15 隐藏和资源 | Mac 实际 hide/unhide；模拟器切到设置后返回同一 PID。Web 销毁画布/模型/GL 资源，Metal 释放模型、缓冲、纹理及 drawable，恢复后重新检查代次及首帧 |
| 16 睡眠唤醒 | Mac 向应用已注册的 NSWorkspace 睡眠/唤醒观察者注入真实通知名，验证释放与新代次重建。物理睡眠周期待补。可用交互命令保持同一缓存，手动睡眠唤醒后核对角色、最后成功绑定和新 generation |
| 18～20 安装与分发 | 合成负例覆盖 ..、绝对路径、链接逃逸、错误摘要、缺失授权、被引用版本卸载、失败升级及回滚。全仓门禁检查二进制、模型/动作及改名资源；公开壳有独立成员允许清单 |

本机两台外接显示器为 2560 × 1440、1920 × 1080，两次实际窗口移动都读到 backing scale 1；iPhone 模拟器 Web 为 DPR 3。macOS 混合 Retina DPI、真实屏幕休眠、iPhone 真机热状态和锁屏保留单独验收位。程序只产出脱敏数值及资源标识，YUI 画面留在本机。

## 工程状态与下一阶段

独立 Renderer 进程从显式本机接口取有界语义命令。Mac Core 继续持有角色与对话的权威写入。现有 M1.4 快照在读取时验证，原文、认知判断和 Consent 留在 Core。角色内不同的情绪或关系标签没有自动动作映射。正常对话无需启动 Renderer。公开资源校验、保护未派发输入和认知预览开关可分别运行。

本机重新执行 M0、M0.1、M0.2、M1.0、M1.1、M1.2、M1.3、M1.4 八个真实 DSH 入口及 Spike A 桥接回归。合成套件包含 60 项 Core/Python、13 项 Spike A、11 项参考 Core、3 项 Node 对账以及新增的 5 项资产与 5 项调度测试。50,000 条权威历史、DSH 冷读基准和固定 Tokenizer 校准另行执行。Linux Contracts 与 Avatar asset boundary 运行 Git 中的合成输入，平台指标来自上述 Apple 本机入口。[双端和故障恢复记录](../../spikes/avatar/evidence/spike-b-apple.json)

M2.1 可在当前 Web Adapter 上验证透明桌宠窗口、点击穿透、键盘可达性、多屏混合 DPI 和真实睡眠恢复，同时对照 Native 的资源占用。OD-010～015 仍需 Founder 决定通道默认值、最终 Renderer、资源包权威与公开模型、支持设备、macOS 壳和 iOS 生命周期策略。OD-027 继续决定资源副本、备份与保留；VOI-001 保持 P1 Proposed。
