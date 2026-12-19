# Side-Edge Living Perch · M3

独立 macOS AppKit 侧边常驻态原型。使用系统框架，在此目录构建。脚本将应用写到临时目录，标准输出只有应用路径。可将 `TMPDIR` 指向仓库外已有的 SSD 临时目录。

## 本机运行

```sh
app="$(./build.sh --test)" && open -n "$app"
```

没有图片时显示 CoreGraphics 徽章。右键菜单提供「停靠侧 → 右侧（默认） / 左侧」、外观、重置位置和退出。重置位置只恢复垂直居中。应用用当前用户的文件锁防止多开，进程结束后系统释放锁。更换素材前先退出已有实例。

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

纯白对照条可用 `./build.sh --preview front.png --white` 生成。四栏依次为右侧常驻、右侧悬停、左侧常驻、左侧悬停。纯白模式取消模拟模糊底色，直接检验描边和雾层。

## 状态一的展开接口

在主线程读取 `PerchPanel.dockAnchor`，或设置 `panel.onExpandRequested = ^(PerchDockAnchor anchor) { … };`。轻点抬起时触发一次涟漪和回调。状态一仅记录展开请求。回调收到当时的值副本，后续定位可重新读取属性，无需接管指针监听或重算曲线。

| 字段 | 含义 |
| --- | --- |
| `side` | `PerchRight` 或 `PerchLeft`，左侧完整镜像 |
| `safeFrame` | 当前屏幕 visibleFrame 与扣除 safeAreaInsets 后屏幕范围的交集 |
| `peakCenter` | 当前弧峰中心，随弹簧进度变化。相对安全区停靠边的距离为 57 至 69 pt |
| `appearance` | 用户选择的深色、浅色或跟随系统模式 |

坐标均为 AppKit 全局屏幕点，原点在主屏左下，允许负值。调用 `present` 后读取。位置比例、停靠侧和外观分别用 `yRatio`、`dockSide`、`appearance` 保存至 `org.uaetheria.side-dock.preferences`。首次启动默认右侧居中、深色星雾。单实例锁为用户 Application Support 下的 `org.uaetheria.side-dock/org.uaetheria.side-dock.lock`。

## 图层与输入

- `PerchGeometry.h` 维护 132 × 260 pt 的窗口、57 pt 的静态弧深和 12 pt 的悬停增量。启动时选择指针所在屏幕，沿停靠边的可用行程以底端为 0、顶端为 1。显示参数变化时保留位置比例。原屏移除时重新选屏。
- `PerchAvatarLayer` 用 ImageIO 将长边限制在 512 px 以内。单图裁边时忽略 alpha ≤ 5/255 的边缘噪点（整图极淡时只裁全透明边），等比放入 108 × 124 pt。右停靠时单图锚点为 (73, 142)，双图仍为 (67, 142)。分层模式请提供同画布、同锚点的透明 PNG，前景绘制头部和手，背图绘制躯干和肩部。两层保留画布，背图只在玻璃内部显示。独立窗口内的背图由 vImage 在载入时做一次 CPU 柔化，桌面模糊由 NSVisualEffectView 实现。背图不可用时退回单图，前景不可用时退回徽章。
- `PerchView` 在弧内叠放背图、雾色、接触阴影和点击涟漪。高光位于前景下方。角色浮沉 1.5 pt，周期 6.3 秒，四角星周期 4.8 秒。悬停时角色向屏内轻探 8 pt，倾斜 3° 并缩放至 1.03 倍。玻璃同步提亮边光与弧内径向微光。浅色柔雾采用 1 pt 白色内高光和淡紫灰外沿。开启减少动态效果时仅保留静态反馈，屏幕休眠时停止动画。系统减少透明度设置会影响模糊感。
- `PerchPanel` 在远离窗口时跳过路径和 alpha 判断。距离窗口超过 320 pt 并连续移动时，暂停全局监听，改为 24 Hz 位置采样。进入 260 pt 范围或静止 250 ms 后恢复逐事件监听并停止采样。若指针从远处瞬间跳进窗口，首帧响应可能延后约 42 ms。只有呼吸可能改变命中的像素才按 12 Hz 复核。6 pt 退出缓冲只控制视觉，透明区立即切换 `ignoresMouseEvents`。AppKit 的开关作用于整个窗口，极快移动并按下时仍可能滞后。应用不合成跨进程点击。
- 按下后屏幕坐标位移一旦达到 5 pt 就锁定为拖拽，回到原点也不触发轻点。位移小于 5 pt 为轻点。

## 验证边界

`./build.sh --test` 需当前用户的图形会话。脚本核对 bundle ID，并扫描本目录及构建目录中的旧命名空间。测试覆盖左右镜像、屏幕安全区、回调坐标、PNG 透明孔洞、分层顺序、悬停、按下与拖拽、偏好恢复及休眠通知。测试将最大化与全屏尺寸的原生滚动视图裁切到面板范围，通过 AppKit 查询点击目标。显示参数变化和休眠使用合成通知。实际全屏空间切换、应用焦点、显示器热插拔及桌面模糊观感需单独实机确认。

## 本地会话协议

在主线程向界面注入遵循 `DockChatService` 的对象。初始消息和流式回调均提供只读快照，回调异步返回截至当前的全文，结束时才附带可选记忆。调用方持有 `DockTurnStream` 到完成或取消。内置模拟器完全在本机运行，输入「小船」或「晚舟」可命中示例记忆，「继续」可测试长回复。
