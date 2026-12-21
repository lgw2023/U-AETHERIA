# H8A · R03 正面站姿与独立预览

[签收地标](../../../docs/art-direction/qiguang-h/h8a-front.md) · [架构契约](../../../docs/art-direction/qiguang-h/h8-fullbody.md)

仅适用 macOS 的 H 独立预览。H01、H6/C2、H7B 和 H6D 的输入与源文件保持只读。构建脚本只改仓外中间文件。H7B 仅用于核对 H6D 的依赖。阅读动作不开放给日常全身，后续 H7C 必须单独验收。侧跟、双侧步态与工作装均未启动。PR #343 保持 Draft，物理屏终审后由用户决定是否合并。

## 坐标与遮挡

- R03 的主发顶、颏、腰扣、双靴最后非零行依次为 210、782、1418、3956。H01 到工作网格的静态变换为 `((x+224)/2,y/2)`。颈根 (405,412.5)，领星 (407,454.5)，腰扣 (413.5,709)，落地 y=1978。全身靴底区采样坐标恒定。小腿权重在靴口前降到零。
- R/L 指角色自身。后向前依次为双叉 tail.R/L、shin.R/L、boot.R/L、strap.R、shorts、panel.R/L、mantle、chest、sleeve.R/L。运动部件沿关节留 2–10 个工作像素的遮挡补底，只在被前景遮住的区域延展。补底只覆盖正面微动范围。不能推断坐姿、步态或侧跟可见面。
- 双叉披尾在腿后独立积分。120 Hz 定步更新呼吸、头部滞后和左右弹簧。半身和全身共用同一个 Acting、Mixer、Tracking、StageH6、TurnPass。H6D 原投影先绘制，保留发下净底和短牌遮挡。裁出母版 (192,64) 起的头肩，按 5/8 正等比绘至 480 × 576。领下工作行 458–480 在同一片元中混合，身体图集没有脸。半身使用 768 × 1024 过滤目标。
- 800 × 2080 只作定位网格。16² 非空块按层、按级紧排，零索引为透明。以线性预乘色编译，腰下逐渐加入 0.18 强度局部反差，颜色用平方根编码保存暗部精度。各层先降到 1 × 1 再分块。四个采样点独立查表，解码后层内双线性、层间线性。身体按等比缩放取 LOD，头部使用 sRGB 目标、硬件全链 Mipmap、三线性和最高 4× 各向异性。离线母版不作为 GPU 输入。

## 资源与失败路径

一次验签后保留不可变 CPU 数据。固定发行公钥、R03 源与包摘要、H6D 依赖和部件顺序。加载前检查索引边界、层级终点、顺序和 Metal 对齐。清空旧代前检查上一命令已完成，清空后核对弱引用。任一时刻只允许一个过滤目标。共享内存 GPU 通过一个 256 KiB 窗口逐段填充专用缓冲。预检失败不发新代，上传失败尝试恢复半身。签名不合格的启动直接拒绝。

|M4 资源|字节|
|---|---:|
|H6 日常含冻结合成面|10,633,216|
|H6D 头部及其常量|1,458,176|
|H8A 常量预留|16,384|
|全身专用目标与含索引图集|6,127,616|
|全身稳态|18,235,392|
|含上传峰值|18,497,536|
|半身稳态|16,400,384|

限额按字节向下取整，稳态 17.53 MiB，峰值 17.78 MiB。系统 drawable 与驱动私有分配不计入应用纹理账本。启动基座另报。仅离线 `--proof` 在同一进程内额外申请可回读 BGRA 目标，最大 2,850,816 B，独立列入 captureBytes，与运行时峰值相加仍须低于 24 MiB。正式预览和长测不申请该目标，不录制桌面。

## 本机复验

所有路径为绝对路径。准备 Xcode、pkg-config、libpng、Python 3、NumPy 和 OpenCV。OUT 为 SSD 上的私有目录。前八个输入与 [H6D](../h6d/README.md) 相同。BODY 和 BODY_PIN 为独立签名的 H8A 包及公钥，签名与包同名并附加 .sig。下例的离线重编译只做一致性校验。发行句柄、包、原画、预览和逐帧原始输出不入库。

```sh
umask 077
python3 compile.py "$MASTER" "$OUT/recompiled"
cmp "$BODY" "$OUT/recompiled"
set -- "$BASE" "$ROOT" "$FACE" "$FACE_ROOT" "$BOOK" "$BOOK_ROOT" "$TURN" "$TURN_PIN" "$BODY" "$BODY_PIN"
bash build.sh "$OUT/build"
bash make-preview.sh "$OUT/build" "$OUT/栖光全身.app" "$@"
"$OUT/build/H8A" "$@" --proof "$OUT/frames"
python3 pixels.py "$OUT/frames" "$OUT/filter.csv"
python3 -B test_gate.py
for mode in swap quiet normal blocked; do
    flag="--$mode"
    case "$mode" in normal) flag=--soak ;; blocked) flag=--pipe ;; esac
    python3 ../h6d/soak.py "$OUT/$mode" "$flag" "$OUT/build/H8A" "$@"
    python3 -B gate.py "$OUT/$mode" "$mode" > "$OUT/$mode.json" || exit 1
done
```

两个长测也可并行，各自独立窗口。读回原始输出验证双靴、透明角、颈根遮挡和逻辑相位。每种动态输出覆盖十秒，每帧推进两个 120 Hz 步。检查图为原始输出最近邻 4×。reversalRMS 统计相邻亮度变化方向反转时较小变化量的均方根，包含主动眨眼、发梢移动。该数值用于定位可疑帧，物理屏仍须单独观察。虚拟屏 presentedTime 为零时保留零值。

双击私有 App，点角色或按 B 换身，S 切换两档窗口，移入跟随、移出回中。A 自动演示，空格暂停，数字 1–9 选口型，0 停止。面板可选十二表情及锁定左转、回中、右转。Esc 关闭。遵循系统减少动态设置。
