# H8B · 双侧步态与伸展

独立实验，依赖 Draft H7C。构建只在指定的仓外目录应用补丁。输入包括已验签的六组 H7C 依赖、R3 的 Metal 中性回读、成对目录与独立 RGBA。禁止提交媒体和构建产物。

用 H7C 的 Pack 编码器，运行 `python3 batch.py CACHE OUT RGBA PACK --inventory PAIRS 8 9 10 11 12 13 14 15 16 17`。OUT 中预置 H7C 媒体与 R3.bgra。所有源片按显示时间戳验证。仅测试批次 V17 的已知披风不符允许带告警编码。两侧独立原片，未翻转贴图。边界余量仅在画布最外 32 像素渐变收拢。sourceBorder 标注原片触边帧，无法恢复画外内容。

以地面上方 30 个回读像素为窗口，Lucas–Kanade 双向跟踪和中值内点选择估计支撑靴位移。x 数组为 300×520 pt 下逐帧反向累计，重复帧保持位置。桌面按窗口高度换算，保留位置取整余量，到屏边回绕。每条循环实有三次接触。点击、呼唤或停步经下一可用 W1 接触点进入 V13 或 V17，W2 缺直接收步片。接触帧索引针对本次素材，重抽后须重标。脚尖离地、换脚和触边需看回读，光流只表示局部估计。

运行 `bash build.sh OUTSIDE`，使用与 H7C 相同的私有启动参数和 --hybrid-proof 回读模式。单测用 `python3 -m unittest test_batch` 和 `swiftc Journey.swift TestJourney.swift -o OUTSIDE/test && OUTSIDE/test`。M4 逐片采样沿用 H7C measure.py 的 sample，试演含 16 次桥。无动作时保留 H6D 实时跟随。桌面横移默认关闭，自动巡演开启。
