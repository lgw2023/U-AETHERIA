# 栖光 C03 · R18 离线配方与复核

继承 R17 `46d7ec3060bcbf1cc11e6a72f2cf32de236303a9`。入口只在离线 rig 调用 r18_head.bind。保留正式 QIGUANG-C03-R09-FULL-BODY-D36、R11/R12/R15 标签、G02 呆毛键、R13 规划与原 Renderer。R16 的 arch 可注入局部弯曲函数，R17 增加可覆盖的投影、接缝范围与末端取样接口，默认调用仍走旧算法。没有加入原画、训练、付费服务或托管计算。

## 逐层读图

舞台 564×728，参考高 620，原点在左上，整数为像素中心，右转角是身体驱动角。头部用 R16 曲线反查，衣片独立反查躯干曲线。测试固定 R13 的运动输入。C 重算 R17。D 分离发束，调整同一对键之间的投影速度并保留原衣装和呆毛。E 叠加颈肩共同边界、衣片与呆毛局部投影。C→D 包括投影进度变化。D→E 的整体差值也包含衣装变化，归因须检查原始层。三个正式角度直接走原始绑定。

- G01 下缘有达到 y436 的分叉，G03 的短卷只到约 y426，S05 在鼻颊外没有这束头发。fan.long.L 从埋入处向内收、向上转至下颌后，fan.short.L 按独立原图坐标显露，按相对深度先解两者，再过下颌边界。原图 Alpha 保留回卷内部空间。曲线列是根、干及尖端的控制带，带内和延拓部分按供体真实轮廓裁定。两张原图无法证明每根发丝的同一性。
- 67.5° 后，temple.edge.L 以远眼外侧为基准增加视差，短发尾单独上移。远脸保持 G03 眼孔，S05 前发细线从根向尾展开。沿鼻梁到下巴用局部深度争用，不补造眼后纹理。近眼沿共享控制点移动。鼻缘记录按 y329–382 逐行给出 y、S05 最右可见 x、G03 鬓发最右可见 x、各自的 z、鼻缘三像素内是否有深色描线。空值表示该层没有过半覆盖。该指标包含前景头发或深色边缘，须结合图像。虹膜和睑缘使用控制点及实图复核。
- 颈皮和下颌随头运动。内领上缘与颈皮复用 collar，外肩披沿两源各自实际肩线裁定。G01 躯干拷贝到的下巴改向颈皮原图 UV，S05 肩外旧发线由头层负责。后摆下层在近腿后投影已有衬里。呆毛只改自由段的横向弯曲和投影宽，沿用原笔触、冠座与根茎。
- 用共同目标横截面登记领、肩披、近袖、门襟、金扣和侧面。内缝按两个源各自的可信度归一求值，最后只合成一次。仅同一衣片内部两源实际有画的区域参与置信修正，未覆盖区域沿用预乘覆盖。远袖来自 R16 独立底稿，袖根和肩披内折按局部斜面深差裁定。躯干、腿、后摆与远袖其余部分按不相交的深度区间合成。远手没有按统计量设定显露曲线。
- 不使用分离组件、闭孔、角度失败表驱动渲染。评估另存前后向浮点头层摘要、全层覆盖、颈部内截面、低 Alpha、逐行描线及历史负空间。中心截面 [244,399,273,425) 连续不代表侧面轮廓合格。视角之间的深度是局部相对关系，无法从平面供体恢复真实厚度。

## 对照接口

scan/surfaces.json 给出共享索引、原图 UV、语义、原图视角、绑定范围和供体预乘缓冲摘要。每带三列为左右控制边及中线，首末行为根与尾。正 z 向相机。静态贴图与 flow.npz 可复用。关键角 NPZ 中的 shared、fan0/1、far、profile 是目标几何，XY 是参考舞台采样坐标，G03 原图 UV 为 (XY−[73,42])/0.196，其他原图按绑定锚和高度换算。核对非线性位移时以逐片元 XY、UV、Z、原始覆盖与贡献图为准。权重包含接缝，贡献以 0–255 为单位，眶区统计使用等效不透明像素。

audit 的 coatXYZ、liningXYZ、socketXYZ、rear-hemXYZ、leg.RXYZ、leg.LXYZ 及相应 Triangles 给出有序表面。衣装横截面在相邻行之间线性插值后按列区间逆映射，非线性区需按相同规则在片元阶段求值。coatUV 和 liningUV 对应原图。WebGL2 可用索引缓冲、浮点坐标附件与独立图集，对照每层 UV、深度、交线、Alpha 和预乘色后用 ONE / ONE_MINUS_SRC_ALPHA 合成。OpenCV 双线性采样保留其分数相位量化。GPU 仍需验证精度、代际失效、读回与释放，离线 1× 解码不能代表模型耗时。

## 本机复跑

沿用 R16 私有素材变量、R16 全身历史目录和已安装的 Python、Chrome、ffmpeg。新建 OUT，输出目录之间互不覆盖。

```bash
assets=("$FRONT_BUILD" "$SIDE_BASELINE" "$G01" "$R08_PACKAGE" "$G02" "$ART" "$HISTORY")
python3 -m adapters.loco.r18_witness "${assets[@]}" "$OUT/scan"
python3 -m adapters.loco.r18_witness "${assets[@]}" "$OUT/reverse" --groups reverse
python3 -m adapters.loco.r18_witness "${assets[@]}" "$OUT/audit" --groups audit
python3 -m adapters.loco.r18_witness "${assets[@]}" "$OUT/full" --groups neutral tenths front-right-4step-R right-front-4step-R front-right-4step-L right-front-4step-L front-right-6step-R right-front-6step-R extra-front-right extra-right-front
python3 -m adapters.loco.r15_playback "$OUT/full" "$OUT/playback"
python3 -m adapters.loco.r18_witness "${assets[@]}" "$OUT/perf" --perf
python3 scripts/local_checks.py --output-parent "$OUT/checkout"
```

比较 scan 和 reverse 的 hashes.json 键值，按毫度区分步距。分组全身回归可拆成不重叠的批次，耗时项单独串行。完整原件、网格、NPZ、逐帧及视频留本机。公开包只列统计、说明与必要裁片。DeepSeek 保持 P0，H01 单列，OD-010、OD-011、OD-012、OD-015 保持开放。

端点附近仍使用同一条登记的领口，避免旧裁片在中性键前过早取回颈部。精细的 S05 前发在自身投影像素足迹内做 3×3 原图覆盖积分，只有这条细线使用该采样规则。眼部与鼻颊维持原采样。正式中性键直接使用冻结图层。
