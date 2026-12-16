# 蓝色大肥鱼 · Q 版正面分层与连续待机 R01

本实验和栖光共用 Studio Recipe v1、编译器、PoseEvaluator 与 WebGL2。沿用独立的 DeepSeek 角色和衣装标识。只读已登记的 `feiyu-native-sample/v1` 全身 E02。外部样本、导出的图层、PSD、网页与证据均留在本机仓库外。

## 复跑

在 Studio 根目录使用已安装 requirements.txt 的 Python、Node 和可由 Node 解析的 Playwright 与 Chromium。将 SAMPLE 指向原件样本目录，将 OUT 指向仓库外尚不存在的目录。Metal 实测使用本机 macOS。执行 verify 时在 OUT 下新建 evidence，重复运行请使用新目录。

```sh
python -m adapters.feiyu.rig "$SAMPLE" "$OUT"
python -m adapters.feiyu.bundle "$OUT"
node adapters/feiyu/scan.mjs "$OUT/packages/current"
node adapters/feiyu/verify.cjs "$OUT" --film
ffmpeg -loglevel error -framerate 30 -i "$OUT/evidence/frames/%03d.png" -c:v libx264 -pix_fmt yuv420p -crf 15 -movflags +faststart "$OUT/Feiyu-idle.mp4"
```

用支持 WebGL2 的浏览器打开 Feiyu.html。拖时间轴或通道暂停，单层查看纹理与网格。回中恢复完整 E02。播放按实际经过时间求值。8 秒包含两次呼吸，头部缓倾，发束、两侧长发和尾鳍有不同相位。第 8 秒回到第 0 秒的运动姿态，手动回中单独验证。视频按 30 fps 离线采样，不能据此判断实时帧率。

## 约束和验收

- 手工标定 22 个可见部件，另存低透明度边缘。左右按角色自身区分。检查原件摘要、编译包中性差分、PSD 重开合成的透明度和可见像素。PSD 不保留全透明区隐藏 RGB。原件独立保留。
- 9 个关节驱动 7 个参数。各裁片共用 36 px 格点和同一组位置权重。静止边缘单独存放。仅对此互斥分区启用 sharedCoverage，将线性采样后各图层的预乘颜色和覆盖率相加。禁止将此模式套到有遮挡或互相覆盖的独立图层。原有渲染默认值不变。
- scan 覆盖 481 个时刻和 128 组参数端点。检查三角形面积比、接缝、足部锁定与相邻位移。verify 以同一变形场下的完整母版为对照，读取实际分层渲染的 63 个姿态，检查颜色、透明度、回中、画布边缘、控制与资源释放。对照图仅由测试加载。这个比较验证分层拼合，不能判断部件划分或动作是否美观。
- 当前关节约束使相邻表面连续。眼睛、嘴、袖口等是可见区域的估计，无法直接拉开。本轮研究已归档，暂停新补绘和专属动作，既有样本用于[Q 版共用动作回归](../../docs/shared-motion.md)。Recipe 未声明生产动作能力。尚未接入桌宠或通过角色美术验收。
