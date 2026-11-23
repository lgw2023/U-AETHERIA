# macOS 常驻桌宠

在仓库根目录运行，环境为 macOS、Xcode 和 Python 3.12。以下命令打开独立的透明 AppKit 窗口，菜单栏的爪印提供恢复、衣装、动作、缩放、移屏和退出入口。

```sh
python3.12 -B spikes/avatar/pet_window.py
```

桌宠原型首次启动使用 **186 × 248 个逻辑点**，位于主屏工作区右下角。之后优先恢复已保存的位置与大小。驻留测试使用相同的初始尺寸，Metal 对照窗在 Web 窗口左边稍作错开。启动记录读取 AppKit 的实际宽、高与 backing scale。

首次无模型时显示静态猫咪。有本机授权的模型可沿用 [Spike B 输入与摘要](../README.md)。将 `AVATAR_LIBS` 指向已核准的本机脚本目录，将 `CUBISM_NATIVE_ROOT` 指向仓库外解压的 Cubism SDK for Native 5-r.5。两种后端使用同一个授权样本。可重复给 Web 指定 `--model`，在菜单中切换同一角色的衣装。

```sh
MODEL="$CUBISM_NATIVE_ROOT/Samples/Resources/Hiyori/Hiyori.model3.json"
python3.12 -B spikes/avatar/pet_window.py --libs "$AVATAR_LIBS" --model "$MODEL"
python3.12 -B spikes/avatar/pet_window.py --backend metal --model "$MODEL"
```

拖动角色改变位置，右键打开操作菜单。点击落在模型声明的命中区后，Coordinator 按当前偏好处理注视与资源声明的 Tap 动作。菜单里的“轻触角色”提供键盘及辅助功能入口。停止状态持续至用户恢复；系统减少动态和角色自己的减少动态偏好共同生效。通过“点击穿透”让整个窗口让出鼠标。可用菜单栏的“显示并恢复交互”或全局 ⌘⌥R 恢复，快捷键冲突时仍可从菜单栏或 Dock 唤回。桌宠为当前应用时也支持 ⌘R。

“状态与设置”分别显示 Host、Core、Renderer、角色和资源状态。“聊天窗口”是显式外部窗口入口，可用 `--chat-app /path/to/Chat.app` 设置已安装客户端，调用只打开应用。窗口配置存放于本机私有目录 `~/Library/Application Support/U-AETHERIA/PetWindow`。需要隔离时传 `--state DIR`，目录由当前用户拥有、权限为 0700。偏好保存显示器 UUID、工作区相对位置、窗口宽度和显示控制。衣装沿用有版本和首帧约束的表现缓存。二者都由桌宠单独管理。

## 连接 Core

已有 Host 可通过 `--core-state` 连接。添加角色、会话及 operation 后读取真实回合的语义表现；关闭、最小化或隐藏桌宠均保留对话。独立启动的 Host 由其所有者管理。若用 `--start-host` 从本入口启动 Host，菜单“退出应用”会沿 Host 原有关闭路径收尾。Renderer 异常退出由 launcher 重新启动，同一私有状态目录只允许一个 launcher。

```sh
python3.12 -B spikes/avatar/pet_window.py --libs "$AVATAR_LIBS" --model "$MODEL" \
  --core-state "$CORE_STATE" --character "$CHARACTER" --conversation "$CONVERSATION" --operation "$OPERATION"
# 可选，启动并管理一个隔离 Host。provider-port 指向已经运行的本机合成 Provider。
python3.12 -B spikes/avatar/pet_window.py --state "$PET_STATE" --core-state "$CORE_STATE" \
  --start-host dsh --node "$(command -v node)" --dsh "$DSH" --provider-port "$PORT"
```

## 复现验收

`m0/runtime` 使用仓库锁定的 DSH 和 Node。下列命令在 zsh 中执行，输出文件位于私有临时目录。测试自行创建隔离 Host、Core、DSH 和合成 Provider。传入第二个 macOS 已授权模型可验证跨衣装的并发首帧确认；仅有 Hiyori 时仍可验证同包 generation 竞争。

```sh
npm ci --ignore-scripts --prefix m0/runtime
OUT=$(mktemp -d)
ARGS=(--node "$(command -v node)" --dsh "$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js" \
      --model "$MODEL" --libs "$AVATAR_LIBS")
python3.12 -B spikes/avatar/pet/acceptance.py "${ARGS[@]}" --repeat 5 --output "$OUT/start.jsonl"
python3.12 -B spikes/avatar/pet/supervision.py "${ARGS[@]}" --output "$OUT/supervision.json"
python3.12 -B spikes/avatar/pet/displays.py "${ARGS[@]}" --repeat 3 --output "$OUT/screens.jsonl"
python3.12 -B spikes/avatar/pet/residency.py "${ARGS[@]}" --seconds 7200 --backend web --output "$OUT/web.jsonl"
python3.12 -B spikes/avatar/pet/residency.py "${ARGS[@]}" --seconds 7200 --backend metal --output "$OUT/metal.jsonl"
python3.12 -B spikes/avatar/pet/evidence.py startup "$OUT/start.jsonl" "$OUT/start.json"
python3.12 -B spikes/avatar/pet/evidence.py displays "$OUT/screens.jsonl" "$OUT/screens.json"
python3.12 -B spikes/avatar/pet/evidence.py residency "$OUT/web.jsonl" "$OUT/web.json"
python3.12 -B spikes/avatar/pet/evidence.py residency "$OUT/metal.jsonl" "$OUT/metal.json"
```

中断记录可用 `evidence.py residency-partial "$OUT/web.jsonl" "$OUT/web-partial.json"` 单独汇总，输出含请求时长、已观察时长和 `completed: false`。复现完整试验时，在新的私有输出目录分别运行上述 Web、Metal 的 `residency.py --seconds 7200` 命令，再用 `evidence.py residency` 核对完整结束标记、退出码和每次实际隐藏／恢复。第 30、90 分钟各隐藏六分钟，采样程序会自动显示窗口。若手动提前恢复，报告会记录实际隐藏时长。

显示器夹具在 WindowServer 注册临时 HiDPI 输出，重排该输出，测试自己的下层窗口及全屏 Space。鼠标输入限制在专用测试显示器内。窗口辅助功能验收只对夹具启动的桌宠 PID 执行操作，需要测试终端已有辅助功能权限。生产桌宠的窗口和快捷键操作通过 AppKit 与 Carbon 完成。单实体屏若提供 HiDPI 模式，给 `displays.py` 加 `--single-retina` 会临时切换该显示器，核对 2× 后恢复原模式。夹具在异常退出清理及独立超时处也恢复原模式。WindowServer 虚拟屏接口仅编入单独测试工具；WebKit 服务 PID 仅在计量构建中查询。

真实睡眠验收可在有 `--trace` 的驻留窗口显示模型后，从系统菜单进入睡眠，再唤醒解锁。需保持测试 Host 与 Renderer 运行，至少经历一次真正的系统睡眠。命令将 powerd 的睡眠/唤醒时间与对应进程的资源释放、新 generation、衣装和 Core 回执对齐。单独发送 NSWorkspace 通知无法生成这项证据。

```sh
python3.12 -B spikes/avatar/pet/power.py "$OUT/web.jsonl"
python3.12 -B spikes/avatar/pet/power.py "$OUT/metal.jsonl"
```

Native 对照覆盖尺寸、位置、显示生命周期与驻留，完整动作仲裁取自 Web 主路径。公开测试使用合成输入。仅本机保存授权样本和运行库，许可范围继续沿用 [M2.0 清单](../../../docs/implementation/m20-live2d-renderer.md)。[M2.1 验收报告](../../../docs/implementation/m21-macos-pet-window.md)
