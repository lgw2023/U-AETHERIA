# 栖光 C03 · R27 陪伴情境

父提交 04604098f5d5a5acfaa49b521e0c870ff41acf5f，树 2d0f1f251685376b4da169f630eb89e3996e0082。只在独立 Studio 使用。产品仍为 QIGUANG-C03-R09-FULL-BODY-D36，DeepSeek P0，H01 独立，OD-010、011、012、015 保持开放。保留 R25 与 R26 原入口和三个 R26 标签。

## 启动与复核

沿用 [R26](r26-studio.md) 的本机私有资产及工具环境。FACE 为历史 C03 Cubism Face R01 的 review 目录。ART25 是已登记的 G01 衣料目录，PAIR26 为 R26 的 final/pair。只监听回环地址。复核使用空目录。

```bash
python3 -m adapters.webgl2.r27_live "${assets[@]:0:6}" "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN" --port 8938
python3 -m adapters.webgl2.r27_live "${assets[@]:0:6}" "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN" --port 8939 --garment "$ART25"
python3 -m adapters.webgl2.r27_control http://127.0.0.1:8938/ "$OUT/control"
python3 -m adapters.webgl2.r27_front_check "${assets[@]}" "$OUT/front"
python3 -m adapters.webgl2.r27_turn_check "${assets[@]}" "$OUT/pair" "$R19FULL" "$ART25" "$PAIR26"
python3 scripts/local_checks.py --output-parent "$OUT/checkout"
```

转身配对可在 R19FULL 之前加 `--groups i/N`，每片使用独立输出目录。保留 R26 索引。端点与运动键共 192 项，逐层浮点数据及最终画布直接比较。另覆盖十进制诊断角、45°–90° 和早段 15°–35° 细扫，共 507 组。正面 72 组另算三角形、预乘、眉墨与刘海次序、嘴部选样、眼睑与虹膜。分层和合成均要求通道差不超过 1，A128 不跨界。固定时钟录制不作为实机持续帧率。

## 一个动作租约

- 继承 R26 Motion 的 ticket、generation、呈现回执与可见时钟。ThinkEnter 与 ThinkExit 使用历史 motion3 的 1.58 s 与 1.20 s，目光先向画面左上，再偏航 −2.3°、侧倾 +2.65°。保持 2.80 s，给首次移视、停顿和小幅回视留出时间。进入期间申请退出则完成进入后收势。保持时眨眼和呼吸延续待机相位。原曲线只有八个头眼眉通道，手部 PSD 只有放松与展掌，沿用自然垂臂。
- 眉高与眉形沿 Face R01 的角色侧别及网格方程，净底、眉墨、刘海依次合成。微笑和专注的目标眉值依据 smile / focus 预设，保留 E02 眼型及独立眨眼。嘴只读取原画 80×40 窗口，按列追踪线心，E01 微笑从中央向两端露出真实笔触，E07 提供较平直的闭口。未拉宽 E02。中性绕过特征采样。
- 单一表情写入点。方向、停止或撤权取消全部。显式表情从当前值起用预设 0.35 s 过渡，优先于动作默认表情，待机可保留至中性，动作末段自动收势。运动曲线接管注视，眨眼仅对眼睑求值。思考保留眉毛不对称，专注幅度 59%，倾听 47%。点击连续演示发送一次 Sequence，按相同动作的完成回执依次问候、倾听、思考、认可。没有媒体播放器、Provider 或聊天接入。
- 转身研究单独装载。E02 和 G01 在公共坐标内登记星尖、脊线、飘带、领尖、肩摆和袖接点，限制位移梯度。以侧发边界按深度裁决星饰、挂点和吊签。S05 的针与环固定，吊坠绕环摆动。R16 远指从掌面末段折向袖内。保留 R26 外轮廓、G02/G03 和原始孔洞修复。局部残差和冻结范围见本机复核记录。
