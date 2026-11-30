# Spike B 双端 Renderer

macOS AppKit 和 iOS UIKit 前台壳各支持两条本地路径。Web 路径在 WKWebView 中运行 PixiJS 与 Cubism，含完整试验控制器和衣装菜单。Metal 路径直接链接 Cubism Native Core，执行模型参数曲线与裁剪绘制，用于对照。两个壳都从仅绑定 IPv4 loopback 的私有桥读取已校验资源。iOS 入口面向本机 Simulator。工程与基准使用隔离资源目录。[实测报告](../../docs/implementation/m20-live2d-renderer.md)

## 运行

需要 Xcode、Python 3.12，模拟器已安装 iOS Runtime。以下命令均从仓库根目录执行。将已经获准使用的 `CubismSdkForNative-5-r.5.zip` 解压在仓库外，设置 `CUBISM_NATIVE_ROOT` 为含 `Core/` 和 `Samples/` 的目录。Web 候选需另设 `AVATAR_LIBS` 为本机 N.E.K.O 的 `static/libs`。启动器校验 Native 库、头文件和 Web 四个脚本的固定摘要。Native 模式可以独立运行。

```sh
MODEL="$CUBISM_NATIVE_ROOT/Samples/Resources/Hiyori/Hiyori.model3.json"
xcrun simctl list devices available
# SIM 为本次选用的 iPhone Simulator UDID
xcrun simctl bootstatus "$SIM" -b

python3.12 -B spikes/avatar/run.py --platform macos --backend metal --model "$MODEL"
python3.12 -B spikes/avatar/run.py --platform ios --sim "$SIM" --backend metal --model "$MODEL"
python3.12 -B spikes/avatar/run.py --platform macos --libs "$AVATAR_LIBS" --model "$MODEL"
python3.12 -B spikes/avatar/run.py --platform ios --sim "$SIM" --libs "$AVATAR_LIBS" --model "$MODEL"
```

默认运行前台基准并退出。`--frames 90` 控制每套模型采样数，`--output /tmp/result.json` 输出脱敏计时。macOS 使用 `--display-probe` 让测试窗口实际移动到每块显示器。Web 基准需要系统允许动态表现，运行中保持窗口可见。它会自行验证停止、减少动态、隐藏和恢复。iOS 基准会前台打开系统设置，再返回同一 Renderer 进程。macOS 睡眠通知夹具使用应用订阅的 NSWorkspace 通知。

```sh
# 默认从本机精选包装载 DeepSeek 蓝色大肥鱼
python3.12 -B spikes/avatar/run.py --platform macos --interactive
python3.12 -B spikes/avatar/run.py --platform macos --appearance Kimi --interactive
```

本页的独立前台预览使用静态形象。macOS 常驻桌宠支持六款逐帧动作、八款表情切换，素材目录、菜单与署名见[桌宠启动说明](pet/README.md)。上方 Hiyori 命令专用于显式的 Cubism 基准。

`--state` 应指向私有、独立的表现缓存目录。省略时进程使用临时缓存。菜单切换模型，动作按钮播放当前模型的一个声明动作，表情按钮应用可用预设。开启注视后点击角色可显式指定注视方向。停止会锁住环境动作，直至新的用户动作。关闭 Mac 窗口或在终端按 Ctrl-C 结束预览。

## 资源和回滚

[候选 Manifest v1](asset-package.schema.json) 描述相对路径、SHA-256、文件尺寸、入口、兼容性、能力、许可和用途。原型只接受本地展开的包；每个目录成员通过文件描述符逐级打开。导入器复制校验后的内容到私有暂存目录，对模型引用做闭包校验，并用内容摘要存放不可变版本。程序、声音和外部 URL 均在当前模型输入范围之外。

`--model` 为已知测试模型生成 Manifest。`--package /path/to/package.json` 可导入同结构的显式 Manifest，入口位于其同目录；可重复指定多个版本。生成的清单位于私有缓存对应摘要目录的 `manifest.json`。同一包的新内容使用新版本号。菜单中选择原版本即执行回滚，两种选择都经过新 generation 的首帧确认。包注册、当前绑定和载入代次存在本机表现缓存 SQLite，角色权威库继续使用 v6。

```sh
python3.12 -B spikes/avatar/assets.py --state "$AVATAR_STATE" active spike-role
python3.12 -B spikes/avatar/assets.py --state "$AVATAR_STATE" disable hiyori 1
python3.12 -B spikes/avatar/assets.py --state "$AVATAR_STATE" uninstall hiyori 1
```

禁用撤下该版本的所有本地绑定。卸载有引用的版本会失败。卸载移除私有导入副本，源目录及 Core 记录保留。

## Core 与回归

显式选择 `--core-state DIR --character ID --conversation ID --operation ID` 时，Mac Web 预览读取指定回合的语义意图。它只收到来源 ID、状态、能力和期限。文字 speaking 使用静态表现，合成播放夹具单独驱动口型。

```sh
PYTHONPATH=spikes/avatar python3.12 -B -m unittest discover -s spikes/avatar/tests -v
node --test spikes/avatar/tests/*.test.cjs
python3.12 -B spikes/avatar/public_guard.py
python3.12 -B -m unittest discover -s m0/tests -v
npm ci --ignore-scripts --prefix m0/runtime
python3.12 -B -m m0.tests.avatar_integration --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js --libs "$AVATAR_LIBS" --model "$MODEL"
```

最后一项启动真实 Host、Core、DSH、Renderer 及可暂停的本机合成 Provider。它在收到带真实 source_event_id 的 speaking 意图后强杀 Renderer，继续文字对话，再用同一缓存启动 Renderer。本地自动检查 只运行合成夹具与全仓资源门禁。可用 `python3.12 -B spikes/avatar/public_guard.py --bundle /path/to/AvatarSpike.app` 检查无模型壳的包成员。含 Native SDK 的本地基准二进制不在公开清单中。

Hiyori Momose © Live2D Inc. This content uses sample data owned and copyrighted by Live2D Inc. Hiyori 的输入保持 SDK 原始设计。其使用条件及软件发布许可见[官方样本条款](https://www.live2d.com/en/learn/sample/model-terms/)和[SDK 发布许可](https://www.live2d.com/en/sdk/license/)。

默认 macOS 桌宠支持在「栖光外观 → 外观管理…」中一次选择样本，安装或修复所选衣装的全部现有资源。安装内容、取消及恢复步骤见[整套安装与修复](pet/README.md#整套安装与修复)。
