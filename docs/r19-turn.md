# 栖光 R19 局部投影实验

基线为 R18 36f9715307cdc91457feb6b48c7e668d4d72f266。A 与 B 分别启用，可独立回退。保留 R09 D36、R11/R12/R15、R16 呆毛、R13 规划和全部中性绑定。两个实验均未接入生产 Renderer。

## A · 原画登记

仅在离线 rig 上调用 r19.bind(rig, refs)。R18 的 bind 继续可用。原点为左上，620 高参考角色，564×728 舞台，整数为采样中心。E02 与 G01 后发末端和肩披在旧所有权图中被同一条裁切边穿过。G01 肩披左缘在原图 x410 附近，沿 y839 至 y845 可见头层向衣装切换。旧头层插值把这段轮廓和 E02 的实心卷发配对。

NAPE 从后发根、分叉、中心和两侧登记到真实末端与相邻肩披，使用未经裁断的原画、共同横截面、双向校准和共享归属曲线。两层在同一目标点只有一个所有者。FORK 负责另一侧向下的卷发，按投影像素足迹积分。两端回到冻结绑定。没有运行时连通域修补。后半程保留原发束和鼻颊交线，调整轨迹并让长短束在埋根处缓入，领口至肩披下折处沿用 R18。

PINS 从肩、袖、腕手、门襟、胸饰分叉和下坠连接登记到腰扣和前摆。近侧为解剖右，远侧为左。共用网格按行求横截面，残差只校正小偏移。衣料、扣、胸饰和近袖腕使用局部前后顺序与各自的取色进度。R16 远袖由原袖根与里衬深度处理。胸饰、手和双扣仍受原合并底稿限制，背面未绘制，无法由这些控制带证明全程无双线。腿、后摆、鞋底、世界接触和落脚规划未改。

## B · WebGL2 局部表面

B 使用独立 R18 原始绑定。r19_cases.py 核对控制网、光流和实际 NPZ，在私有目录生成静态图集、控制带和 CPU 对照。页面只可请求列明的着色器、模块、控制参数和静态纹理。CPU 参考像素不提供给页面。r19-surface.mjs 中 pose 和 sleevePose 连续计算目标几何。60°–70° 播放只读取两套衣装控制带和远袖参数，每帧上传小网格，先绘制袖根，再用 ONE 与 ONE_MINUS_SRC_ALPHA 合成前衣片。其他局部为逐姿态诊断，未整合成实时头部。

顶点将 (x+0.5,y+0.5) 映射到裁剪空间并翻转 y。片元反算参考坐标，原生 UV 以纹理像素为单位，扣掉静态裁片原点后使用 texelFetch，越界透明。导出时用已知斜坡分别探测 OpenCV 双通道残差和四通道 RGBA 的实际双线性取样。两条路径可以独立采用 1/32 相位或连续分数。在本机 OpenCV 5.1.0，前者量化、后者连续。诊断时两者均可指定 32。R17 三角插值、R18 行截面逆映射和中央差分残差分别求值。浮点舍入可能使个别点落在相邻相位。正 z 朝相机，深度只在局部有效。两表面争用积分两个前后次序，深差绝对值不大于 1e-6 时由固定语义顺序的第一层优先。无深度写入。单片元同时处理两层，袖根与前衣片按已知顺序分两次绘制。

诊断模式要求四个浮点附件且检查完备性，分别输出预乘 RGBA、两组原生 UV、两组 z 与采样覆盖、两层可见 Alpha 与权重。独立读回目标网格和片元 XY。播放使用普通画布，计时扩展缺失时只报告 CPU 与间隔；失效查询丢弃。批末 fence 证明队列完成，等待包含轮询间隔。读回单列。所有计时均不测物理屏幕呈现。

## 私有素材复跑

沿用 R18 变量，OLD 为 R18 的 final，OUT 下各目录开始时不存在。R19 A 的分组时钟与 R18 相同。

```bash
assets=("$FRONT_BUILD" "$SIDE_BASELINE" "$G01" "$R08_PACKAGE" "$G02" "$ART" "$HISTORY")
python3 -m adapters.loco.r19_witness "${assets[@]}" "$OUT/scan"
python3 -m adapters.loco.r19_witness "${assets[@]}" "$OUT/full" --groups neutral tenths front-right-4step-R right-front-4step-R front-right-4step-L right-front-4step-L front-right-6step-R right-front-6step-R extra-front-right extra-right-front
python3 -m adapters.webgl2.r19_cases "${assets[@]}" "$OUT/inputs" "$OLD"
python3 -m adapters.webgl2.r19_check "$OUT/inputs" "$OUT/comparison"
python3 -m adapters.webgl2.r19_check "$OUT/inputs" "$OUT/preview" --perf
python3 -m adapters.webgl2.r19_pair "${assets[@]}" "$OUT/paired" "$OUT/preview"
python3 scripts/local_checks.py --output-parent "$OUT/checkout"
```

正常速度视频检查沿用 r15_playback。公用包只包含必要裁片和脱敏数据。保留 DeepSeek P0、H01 独立美术轨道以及 OD-010、OD-011、OD-012、OD-015。
