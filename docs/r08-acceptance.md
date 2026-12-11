# Avatar Studio R08 · S05 上半身与 D36 反摆

R08 继承 R07 `5db45e2e4b683203d73e0d3ff405a3e661327e62`。S05 使用用户指定的 Gemini 第三张单视角 WebP。原件实测 1,117,410 字节，928×1082 RGBA，SHA-256 `c4fcecf7263ad90baa5630864ca95c213bc480443227f76701616bf3bed5169d`。远端记录为 70,470 字节，SHA-256 `c9c3c4844fabf19ab732cb6ab0e71e3f1be8ab43149919eae1e4fea1f52d87a3`。两次验收使用的文件摘要不同，R08 的结论依据本机重新注册与 GPU 实测。

注册对冻结 `S05.png` 使用 `[418,872,665,1160)`。先预乘 Alpha，以 OpenCV INTER_AREA 缩至 247×288，再恢复直通 RGB。原袖手的不透明所有权内有 18,915 px，注册像素 Alpha 全为 255。独立供体覆回原袖手后，原画全幅直通 RGBA 零差，包含透明 RGB。重开分层 PSD 后全幅也为零差。

衣料按固定肩下及躯干、腰部与门襟、后衣摆与内衬、近右腿根和腿带分层。后衣摆位于腿层后方，腿根与腿带跟随解剖右侧网格并位于前门襟后方。原袖口与手缘的邻接图层采用候选像素制作局部羽化覆盖。显露由原 R07 连续摆臂参数驱动。中性时所有新增层保持隐藏。

## 实测

| 项目 | 结果 |
| --- | --- |
| 样本 | 中性 1，独立摆臂 257，D36 起步、稳态、刹停各 257 |
| A128 缺件并集 | D36 1,284 → 0 px。独立摆臂 1,519 → 0 px |
| 新增闭孔 | 4／8 邻域均为 0 px |
| 保护与中性 | 扫描窗外 RGBA 零变化，肩根零位移，GPU 中性及恢复中性预乘 RGBA 零差 |
| 实际腕端横移 | −7.880／+7.914 原画 px。最小三角面积比 0.897 |
| 脚锁 | 支撑足世界坐标残差不超过 7.11×10⁻¹⁵ 原画 px。36 px 根位移对照 A128 零差，通道峰值误差 1 |
| 控制 | 暂停与恢复首帧同图，保持帧零遮罩上传、零网格上传，旧 generation 拒绝，GPU 资源释放 |
| 显示 | 186×248、372×496，两档浅深底。近臂反摆在小档可见，裁片放大仍看得到个别金边或腿根的细小色阶衔接 |
| 摆幅探索 | 同一门禁复查约 −9.84／+9.90 px；正式预览采用约 ±8 px |

本轮交付独立本机预览与登记素材。源 WebP、PSD、注册 PNG、WebGL2 实际样片和逐帧记录保留在 SSD1。S04 按解剖左臂准备独立参考、缺区遮罩和冻结身份，等待可注册的完整单视角回件。

## 复跑

在 Studio 根目录沿用 [R05 本机 Python 与 LOCO 环境](r05-acceptance.md)，该环境还需提供 OpenCV。每次输出使用新目录。

```sh
"$STUDIO_PY" adapters/webgl2/r08_s05_registration.py "$S05_WEBP" "$R04/assets" "$R08/registration"
"$STUDIO_PY" adapters/webgl2/r08_s05_upper.py "$R04/assets" "$R08/registration" "$R08/gpu"
"$STUDIO_PY" adapters/webgl2/r08_s05_upper.py "$R04/assets" "$R08/registration" "$R08/gpu-wide" --arm-scale 1.25
"$STUDIO_PY" adapters/webgl2/r08_s05_upper.py "$R04/assets" "$R08/registration" --serve
```

预览使用脚本打印的本机地址，通过播放、暂停、继续和停止观察两档画布。GPU 证据见 `gpu/report.json`、`gpu/frames.json` 和各阶段 PNG。常驻 30 分钟验收及生产 Renderer 集成留待独立交付。
