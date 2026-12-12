# Avatar Studio R20 · 右转实验

基线 7c518ed1db222664efd5c515dd1dff05b928898b。独立入口只绑定 127.0.0.1。默认仍为 QIGUANG-C03-R09-FULL-BODY-D36。生产、R11、R12、R15、历史脚本与旧冻结标签均不变。

## 私有复跑

使用 R19 说明中的七个 assets 参数，PYTHONPATH 还需已有的 adapters/loco、adapters/webgl2 和 LOCO R02-B。R19FULL 指已核过提交的 verified/full，R18FINAL 指 R18 的 final。使用新的私有输出目录。以下示例使用 Bash 数组。

```bash
assets=("$FRONT_BUILD" "$SIDE_BASELINE" "$G01" "$R08_PACKAGE" "$G02" "$ART" "$HISTORY")
python3 -m adapters.webgl2.r20_live "${assets[@]:0:6}" "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN" --port 8902
# 另一个终端使用相同环境
python3 -m adapters.webgl2.r20_perf http://127.0.0.1:8902/ "$OUT/perf"
python3 -m adapters.webgl2.r19_cases "${assets[@]}" "$OUT/inputs" "$R18FINAL"
python3 -m adapters.webgl2.r19_check "$OUT/inputs" "$OUT/local"
python3 -m adapters.webgl2.r20_check "${assets[@]}" "$OUT/gpu" gpu "$R19FULL"
python3 -m adapters.webgl2.r20_check "${assets[@]}" "$OUT/0" 0/1 "$R19FULL"
python3 scripts/local_checks.py --output-parent "$OUT/checkout"
```

CPU 可并行使用 0/4 至 3/4，各自写独立目录，共享同级 gpu。每次检查先核对 1,619 个原姿态和 1,715 个支撑锚，再增加 23 个关注姿态。二进制为小端 float32，按 .meta 顺序存各层矩形，最后一幅为 564×728 预乘合成。行从下往上。关注姿态每层有四个附件，额外三个依次为两组 UV、局部 z 与两路覆盖、两路局部贡献及权重。后写的子面仅描述该次解析，前面已有的底色不计入局部贡献。最终可见 Alpha 用所有后续图层的透射率独立复算。归档的直接绘制、逐层浮点复合和 GPU 分别比较。完成采集不代表等价通过。A128、额外组件、负空间、峰值位置和中性键独立判定。

## studio.surface/20.1

r20.py 编译静态图集、源登记与共享三角网。内容 SHA-256 作为纹理引用，浏览器上传前复验。像素中心是左上原点的整数坐标。stage 为 564×728，参考身高 620。源裁片保留原点，UV 以原生像素为单位。基础网格用未吸附的顶点生成每三角形局部仿射系数。分开保存整数平移与小数偏移，避免金属后端的投影舍入提前跨过 remap 相位。五通道取色拆为 RGBA 与有符号轮廓距离，后者只控制覆盖。双通道残差、四通道颜料、五通道原路径及单通道归属各自探测相位。纹理外部透明。R19 的双 32 相位诊断仍可单独执行。

r20_live.py 只发送当前姿态的顶点、横截面、曲线参数与运动事件。R13 转身与 D36 步行使用同一 TurnSession 和确认序列。拖动是独立查看姿态，切回运动从登记端点起步。相机跟随世界根水平位移，保留世界足点与接触方向。右向行走沿用原 R09 WebGL2、动态遮罩和近臂反摆。暂停冻结时间，隐藏清空显示，撤权销毁两套浏览器资源并退休租约。本机服务继续持有可复用的静态源，结束进程才释放。

有序组限于登记的远衬、后摆、左腿靴、右腿靴、前衣、头与呆毛。普通图层按预乘 source-over 合成。轮廓距离不参与空间排序。袖根与内折按斜面深差裁切。局部鼻颊按两种顺序积分，深差绝对值不超过 1e-6 时固定第一语义优先。共享衣料上的扣、肩披、胸饰和袖口按局部 z 选唯一材质坐标。任意多张透明交叉面超出此契约。普通播放和诊断都保留浮点工作层，三张额外浮点附件仅用于诊断。

## 判定范围

r20_art.py 单独试验发尾足迹、左手腕和胸饰可见正面。未绘出的背面和遮挡底布不作为真实供体。默认 GPU 保持 R19-A 的实际材质，便于测量迁移误差。技术冻结要求完整配对、逐差点解释和控制实测。美术准入还需独立轮廓和运动复核。DeepSeek P0、H01 和 OD-010、OD-011、OD-012、OD-015 保持原状态。
