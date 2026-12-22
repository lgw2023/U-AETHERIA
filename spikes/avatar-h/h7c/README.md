# H7C · 栖光坐读

[签收范围与门槛](../../../docs/art-direction/qiguang-h/h7c.md) · macOS 独立 Metal 实验。所有素材、私钥句柄、签名包、App、逐帧输出和设备证据留在仓外。H01、H6、H6D、H7、H8A 均只读。构建时只对私有输出目录中的副本应用补丁。

## 输入与核算

- `slice.py` 验证已签收的 5 个 SHA-256，在预乘线性光中降采样。800 × 2080 定位网格允许 S4 的尾端和手指伸出中线两侧。裁切矩形逐层控制在网格宽度内。先做选择性蓝色校准，再逐层生成到 1 × 1 的全链。非空 16² 块按内容去重，每行 64 块，ASTC 4×4，每块 256 B。零索引恒透明。采样先查询各像素所属块，解码平方根颜色，再作双线性与级间插值。保留真实衣料内透光与轮廓覆盖率。
- `Stool.png` 对应首轮 02-stool。远腿与后撑、披尾、座面与动态压力阴影、近腿与前撑、身体按深度绘制。S1–S3 沿用 S2 的双靴、腿与披尾。S4 独立分出后胫，双支撑交接前分时卸重。头部只取 H6D 输出，沿用 R3 的 480 × 576 多级过滤目标、颈枢轴及 1.02 刚体比例。掌颊共用呼吸位移，卸掌后再开放追踪。
- `Movement` 只编排姿态和意图。H7 Reader 保存页、行、点、插值、视线和随机状态，随同一个 120 Hz Actor 推进。纸张是沿斜书脊投影的 32 段曲面，指腹独立遮挡。S2 不加载正面书图集。持久范围沿用 H7 的会话，退出进程后不保留。过渡采用有限原画与局部关节运动，姿态边界仍需实机目检。
- 预检签名、依赖、尺寸、索引和对齐开销后，串行队列在上一命令完成后清退旧目标、索引和压缩纹理，并核对弱引用。复用一个 256 KiB 窗口。坐姿和 R3 无双身驻留。系统 drawable、驱动及 CPU 来源另列，离线诊断额外目标计入 24 MiB 约束。诊断仅读本进程自己的 Metal 目标。

## 私有构建

沿用 [R3 前五对输入](../h8a/README.md)。第六对为签名坐姿包及固定公钥。依赖 Xcode、libpng、pkg-config，离线编译另用 NumPy、OpenCV、astc-encoder-py 0.1.12。目录使用绝对路径。不要在仓内生成或提交资源。

```sh
umask 077
python3 -B slice.py "$ANCHORS" "$OUT/recompiled"
cmp "$OUT/recompiled" "$SEAT"
bash test.sh "$OUT/unit"
bash build.sh "$OUT/build"
set -- "$BASE" "$ROOT" "$FACE" "$FACE_ROOT" "$BOOK" "$BOOK_ROOT" "$TURN" "$TURN_PIN" "$BODY" "$BODY_PIN" "$SEAT" "$SEAT_PIN"
bash make-preview.sh "$OUT/build" "$OUT/栖光坐读.app" "$@"
exe="$OUT/栖光坐读.app/Contents/MacOS/H7C"
"$exe" "$@" --proof "$OUT/frames" > /dev/null
python3 ../h6d/soak.py "$OUT/swap" --swap "$exe" "$@"
python3 -B gate.py "$OUT/swap" swap
```

`--proof` 标准输出为 600 × 1040 的预乘 BGRA，120 Hz 每两步输出一帧。原始流只在本机处理。另写 324 张组合回读、指定演示帧与 frames.csv。实窗 `--window-proof` 另开目录记录每代首帧，按 `window` 复核。普通 `--soak`、满管道 `--pipe`、安静 `--quiet` 分别使用 `normal`、`blocked`、`quiet`。每次用空白新路径。CPU、GPU 回调、提交间隔和实际呈现分别报告。设备不能提供呈现戳时不作推算。

双击 App。面板可选站立、落座中间姿态、端坐、坐读或托腮。翻页后可撤页，松指后完成落页。呼唤保持一轮回应后自动静默，静默按钮可提前结束。A 自动演示，B 坐读与站立切换，S 切换窗口，空格暂停，Esc 退出。数字 1–9 选口型，0 停声。鼠标移入跟随，移出回中。手动表情和口型可覆盖演示。

## 构建 4 的复核口径

预览包使用独立标识，双击启动不依赖工作树。交付前另用 Launch Services 启动并自动选择若干动作，然后关闭。定时窗口不接收鼠标事件，以免用户移动和点击改变测试姿态。自动换载在每个双秒周期先显示站姿，再轮换 S1、S2、S3。该压力模式直接指定首帧姿态。正常预览和演示经过完整坐站、收书与离掌路径。

- M4 上只建一个共享堆，站姿使用 4,330,496 B，坐姿使用 2,801,252 B。资源退场时要求旧引用消失且堆的 usedSize 归零，才创建新身形。两态都按整堆计费。H6、H6D 与常量共 12,107,776 B，头部过滤目标和身形堆共 6,062,080 B。稳态 18,169,856 B，含单上传窗口 18,432,000 B。最大离线回读目标另计 2,850,816 B。
- 单凳、三姿态、S4 和局部件合计 14 层，10,321 个唯一块，23,026 个索引。补底在前臂后方采样同一图集的袖片。头颈和衣领共用同一退掌位移。托腮时头姿固定，眼睑、微睁与瞥视可变。离掌后的追踪由 H6D 连续积分。
- 独立计时、逐帧同步读回和真实显示分开判定。同步回读有强制 GPU 等待与文件写入，不能用它计算预览成本。安静模式按 12 Hz 单独计时。高频模式按 60 Hz 计时。保留所有零呈现戳与未达标轮次。不能用提交间隔替代屏幕呈现。

```sh
python3 -B test_gate.py
"$exe" "$@" --proof "$OUT/capture" | ffmpeg -v error -f rawvideo -pixel_format bgra \
    -video_size 600x1040 -framerate 60 -i - -c:v ffv1 -pix_fmt bgra "$OUT/proof.mkv"
python3 ../h6d/soak.py "$OUT/window" --window-proof "$exe" "$@"
python3 -B check_pixels.py "$OUT/capture" "$OUT/window" "$OUT/proof.mkv" "$OUT/cheek.csv"
```

单测逐步覆盖 0 到 996，呼唤恢复和显式撤回分别核对。回读校验每一帧坐稳后的双鞋底与左侧近凳脚，另外核对 61 个实窗首帧。掌颊检查使用 121 帧内三个接触截面、眼睑变化与颈部姿态。该检查能发现可见空隙、接触线消失或漂移，不能证明任意视角的三维碰撞。面向用户的 60 fps 视频只保留合成后的 RGB，私有 BGRA 流不对外分发。
