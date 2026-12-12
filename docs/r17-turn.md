# R17 · 栖光局部深度和材质实验

从 R16 `f3b59d68b8d7544bd4b08acd9ddc2592b3f81218` 独立运行。仅 `r17_witness` 创建的离线 rig 可以换用 Candidate。D36、R11、R12、R15 原有冻结点和 R13 规划保持原状。DeepSeek 为 P0，H01 独立。OD-010、OD-011、OD-012、OD-015 保持开放。

## 归因

舞台使用 564×728 像素，左上为原点，整点为像素中心。A 路径直接执行 R16。r17_trace 只在单线程回放时观察原函数返回前的参数和采样结果，逐张比对历史 RGBA。每个角度的 NPZ 保留目标顶点、网格源 UV、实际局部采样图和覆盖图。coverage 中不带 Raw 后缀的是每层 Alpha 乘以所有前景透射率。blockedBy 按实际前后关系记录遮挡量。

- R16 先用头部标定曲线反查绑定角。第二段的第 6 列以右在 u≥0.49 直接改用 S05，边界为 78.525°。近眼在 u≥0.5 时换源，两个区间分别为 56.25° 和 78.75°。鼻侧的切换还包含右侧发束、星饰和背景。源 Alpha 会随之切换。
- 衣身的平滑权重不能保证最终取色连续。内缝混合 Alpha 小于 254 时可能改取较不透明的一源，253 和 255 的组合在等权处跨越判断。袖根还有第二段侧面权重、下层远袖投影和头部颈线三个变量。
- 以后一帧的顶点、采样和前景为准，仅回拨硬选择的时间。衣装回拨材质时间并重算内缝。再固定原帧已有像素的直通色，只改变覆盖，首次出现的像素采用回拨后的颜色。分别记录覆盖变化、UV 与其他取色、最终选择器三步。差分均为预乘 RGBA 最大通道差，范数不可相加。不能把材质切换造成的 Alpha 跳变再次算入几何。

## 头部试验

`r17_depth` 采用共享索引的三角带，沿左上到右下对角线插值原图 UV 和深度。正深度朝向相机。相交的两片先分别求前后覆盖，交线按单像素足迹积分，等深时按稳定 ID 裁决。导出的 digest 对应解码预乘采样缓冲，G03 和远袖 PNG 仍在 R16 入口核验原件摘要。

B 在 R16 上只接入 G03 远面与 S05 近面交叠区，近眼仍可硬切。45° 至 67.5° 前没有侧面穿插，B 保持 A。C 在相同交叠区外使用逐行校准的眼睑、虹膜、耳、鬓角和脸缘坐标。三视图共享 12×16 控制点，三角带只在各自的局部域使用。G03 远眼、远鬓、左侧星饰随远面后移，S05 供给鼻颊和前发。两片的相对深度由侧面边界和分行投影推定，无法从这些原画得出真实颅骨形状。子域共享两张深度面，未分离出每根发丝或眼球背面。

残差在相邻两源的共同中间坐标双向配准。往返不一致限制残差影响，平滑仅用于坐标场。原画由最终 UV 直接采样一次。眼睑、虹膜同相，其他局部按各自阶段求取单个预乘结果。投影进度在 G03 前减速，之后随侧面显露加速。C 同时改变配准和局部投影进度，B→C 的差值包括二者。轮廓缺乏对应和颈线归属仍需肉眼检查。未采用整头淡化、补洞或检测结果反馈。

## 复跑

沿用 R16 的 Python 3.13 环境和素材变量。HISTORY 是 R16 的 final/full，OUT 是新的本机私有证据目录。所有命令在工作树根目录执行。

```bash
assets=("$FRONT_BUILD" "$SIDE_BASELINE" "$G01" "$R08_PACKAGE" "$G02" "$ART" "$HISTORY")
python3 -m adapters.loco.r17_trace "${assets[@]}" "$OUT/trace"
python3 -m adapters.loco.r17_witness "${assets[@]}" "$OUT/scan"
python3 -m adapters.loco.r17_witness "${assets[@]}" "$OUT/full" --groups neutral tenths front-right-4step-R right-front-4step-R front-right-4step-L right-front-4step-L front-right-6step-R right-front-6step-R extra-front-right extra-right-front
python3 -m adapters.loco.r15_playback "$OUT/full" "$OUT/playback"
python3 -m adapters.loco.r17_witness "${assets[@]}" "$OUT/perf" --perf
python3 scripts/local_checks.py --output-parent "$OUT/checkout"
```

完整回放只作历史兼容性检查。可将 --groups 拆成互不相交的进程批次，性能短测须单独串行。scan 以毫度标识步距，正反向比较独立求值的头部浮点层。耳眼等地标为目标控制点，冠部取自真实 Alpha。遮挡数据为两片在局部接缝内的贡献，远眼按 G03 眼孔区域、星饰按左侧金色筛选，不能视作逐像素人工语义标注。闭孔保留全部候选供逐行复核。

先检查鼻颊、远眼、发束及颈侧能否稳定交接，再决定是否进入肩袖。GPU 可复用索引、原图 UV、局部深度和离线残差场。建议静态图集和双层附件分开，单次求解交线覆盖及同面材质，再以 ONE 和 ONE_MINUS_SRC_ALPHA 合成。先对照 CPU 的中间深度、贡献图和最终 RGBA，单列 GPU 时间、提交与回读。保留代际失效和释放路径。尚无生产接入。
