# Side-Edge Living Perch · M2

独立 macOS AppKit 侧边常驻态原型。使用系统框架，在此目录构建。脚本将应用写到临时目录，标准输出只有应用路径。可将 `TMPDIR` 指向仓库外已有的 SSD 临时目录。

## 本机运行

```sh
app="$(./build.sh --test)" && open -n "$app"
```

没有图片时显示 CoreGraphics 徽章。右键可以选择外观、重置位置和退出。应用用当前用户的文件锁防止多开，进程结束后系统释放锁。更换素材前先退出已有实例。

```sh
open -n "$app" --args -avatarImage "$HOME/Pictures/avatar.png"
```

以下命令生成对齐的测试前后景、四栏离屏对比图和应用，并启动分层示例。

```sh
app="$(./build.sh --preview)" &&
dir="$(dirname "$app")" &&
open -n "$app" --args -avatarImage "$dir/front.png" -avatarBackImage "$dir/back.png"
```

对比图为同目录的 `preview.png`。也可执行 `./build.sh --preview front.png [back.png]`，方括号表示可选参数。预览使用实际前景和玻璃装饰图层，以合成渐变代替桌面和系统模糊，不采集屏幕。

## 图层与输入

- `PerchGeometry.h` 维护 132 × 260 pt 的窗口、52 pt 的静态弧深和 8 pt 的悬停增量。启动时选择指针所在屏幕，沿右缘的可用行程以底端为 0、顶端为 1。显示参数变化时保留位置比例。原屏移除时重新选屏。
- `PerchAvatarLayer` 用 ImageIO 将长边限制在 512 px 以内。单图裁掉全透明留白后等比放入 108 × 124 pt。分层模式请提供同画布、同锚点的透明 PNG，前景绘制头部和手，背图绘制躯干和肩部。两层保留画布，背图只在玻璃内部显示。独立窗口内的背图由 vImage 在载入时做一次 CPU 柔化，桌面模糊由 NSVisualEffectView 实现。背图不可用时退回单图，前景不可用时退回徽章。
- `PerchView` 在弧内叠放背图、雾色、接触阴影和点击涟漪。高光位于前景下方。角色浮沉 1.5 pt，周期 6.3 秒，星光周期 4.8 秒。悬停时角色向左轻探 5.25 pt 并倾斜 1.5°。开启减少动态效果时仅保留静态反馈，屏幕休眠时停止动画。系统减少透明度设置会影响模糊感。
- `PerchPanel` 在远离窗口时跳过路径和 alpha 判断。距离窗口超过 320 pt 并连续移动时，暂停全局监听，改为 24 Hz 位置采样。进入 260 pt 范围或静止 250 ms 后恢复逐事件监听并停止采样。若指针从远处瞬间跳进窗口，首帧响应可能延后约 42 ms。只有呼吸可能改变命中的像素才按 12 Hz 复核。6 pt 退出缓冲只控制视觉，透明区立即切换 `ignoresMouseEvents`。AppKit 的开关作用于整个窗口，极快移动并按下时仍可能滞后。应用不合成跨进程点击。
- 按下后屏幕坐标位移一旦达到 5 pt 就锁定为拖拽，回到原点也不触发轻点。轻点触发一次 `onExpandRequested` 并记录事件，M2 不打开对话面板。外观和 `yRatio` 保存在单独的 `net.ultrahardcore.aetheria.side-dock.preferences` 域中，默认深色星雾、右缘居中。

## 验证边界

`./build.sh --test` 需当前用户的图形会话。测试覆盖几何、PNG 透明孔洞、分层顺序、悬停、按下与拖拽、偏好恢复及休眠通知。测试将最大化与全屏尺寸的原生滚动视图裁切到面板范围，通过 AppKit 查询点击目标。显示参数变化和休眠使用合成通知。实际全屏空间切换、应用焦点、显示器热插拔及桌面模糊观感需单独实机确认。
