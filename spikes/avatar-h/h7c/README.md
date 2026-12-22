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
