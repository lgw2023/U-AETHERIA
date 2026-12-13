# 栖光 C03 正面语音研究

继承 lgw/avatar-studio-r27 8af90093c309afb18937b89de81e04f88ef35638，树 19df038284142dffdb58df1a7afd6beea8351ac2。仅供独立 Studio。生产组合 QIGUANG-C03-R09-FULL-BODY-D36 不变。DeepSeek P0，H01 独立，OD-010、011、012、015 开放。转身沿用原入口。回退时关闭 R28 页面，使用 R27 工作树及三个原标签。

## 本机运行

复用 [R27](r27-studio.md) 的环境、私有 FACE、WAVE_PSD 和 MOTION_ROOT。R28_AUDIO 指向四个按页面顺序编号的 WAV。用 macOS say 的 Tingting，以 182 语速逐句保存 AIFF，再以 ffmpeg 转单声道 24 kHz PCM，前置 120 ms，尾部补 160 ms。无需网络和凭据。

```sh
python3 -m adapters.webgl2.r28 "${assets[@]:0:6}" "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN" --port 8940
python3 -m adapters.webgl2.r28_check "${assets[@]}" "$OUT/front"
python3 -m adapters.webgl2.r27_control http://127.0.0.1:8940/ "$OUT/control"
python3 scripts/local_checks.py --output-parent "$OUT/checks"
```

R27 指向 R27 本机证据根。复用 accepted/front 的 72 个历史参数，在新绑定上重新栅格化，再测 32 个开合、圆唇、微笑、眨眼、撤销及时间轴姿态。检查脚本按层比较 NumPy 与真实 GPU 浮点读回，预乘差上限 1，A128 跨界为 0。完整证据、PSD、纹理及脚本环境只留在本机。

## 美术注册

正面原画 1086×1448，沿用左上原点的 (514,704,80,40)。E01、E02、E07 闭口和眉眼仍用 R27。Face R01 的 ParamMouthOpenY 和 ParamMouthForm 采用 [0,1] 与 [-1,1]。研究 PSD 提供 E02 净底、E03 圆口和 E06 笑口各自的腔体、下方暖色和双缘。按列配准上下界，内缘保留独立采样带，暖色受腔体遮罩，边缘污染由原画修正。局部三倍采样后缩成 16 档非零开度 × 17 档嘴形，与原闭口共用特征图。运行时仅在嘴窗内插值，开度为零时绕过。小档的极小开度会受像素覆盖限制。

## 同一动作租约

Speech、Timeline、Inspect 都使用现有 Context 的 ticket、generation、时钟与提交回执。Dialogue 和 Interrupt 按既有动作收势顺序排队。动作进入后返回 serial。外部输入随姿态请求附带 voice，字段为 generation、serial、time（秒）、open、form、tail、done。只接受当前租约和当前片段的单调位置。语音独占开度，表情仅提供眉眼与剩余嘴形空间内的微笑偏移。结束说话保留合法表情。全局停止与方向接管按 R27 取消全部。隐藏挂起播放上下文，显示后按原暂停状态处理。撤权、退出和错误均释放音源。后续接入只需提供本地可播放对象与上述时钟事件，不接管消息路由。

D1 使用 r28_speech.KEYS 的 4.65 秒手工关键点和分段平滑插值。D2 由同一 Web Audio 缓冲区取 20 ms RMS，每 10 ms 采样，七点三角平滑。以 AudioContext.currentTime 减实际排定的起播点求值。音量只控制开合，不识别中文音素。页面保留有界采样记录，request、received、submit 为浏览器单调毫秒，poseAt 为服务端单调毫秒，evaluation 为本次求值耗时。两个时钟不直接相减。事件延迟按每个 10 ms 时间点到首次覆盖该点的提交后音频时钟计算。测量止于绘制提交与画布拷贝，不包含扬声器和物理屏幕延迟。
