# Avatar Studio R09 · 栖光双向 D36

R09 从 R08 提交 `a4fd36fb9aad7bbddabf1c27f839604f94e3092c` 建立。R08 ZIP 和其匿名下载副本复核为 `ecf41c99bfc79fa4165ce67f71adb62b1367814f671cadaa024ca8578146e120`。S05 正式单视角 WebP 为 1,117,410 字节，SHA-256 为 `c4fcecf7263ad90baa5630864ca95c213bc480443227f76701616bf3bed5169d`。此前远端 70,470 字节的 WebP 摘要不同。S05 正式预览继续采用 R08 八层与约 ±8 原画 px 摆幅。约 ±9.9 px 的扩大版保留为独立候选。

## S04 补绘与中性

用户从原生 Gemini 对话提供实际拖出 PNG。文件为 4,800,689 字节、1841×2240、RGBA，Alpha 最低 0、最高 255，SHA-256 为 `076e85d06c52c882efdbfa0080bc324d2a3fa8f5797da94564f9bc5f0b97f447`。侧边浏览器候选在双扣下新增了深蓝紫双尖门襟。正式供体采用原生 PNG。

S04 原画 1086×1448，文件摘要 `a3a1c959da73494e204fbb490ca5f496fe9c25f18605ac7c0e5864728b804488`。近侧左袖、袖口和手由原 `[487,906,615,1131)` 图层与肩、肘、腕轴驱动。源裁片按预乘 Alpha 处理，相邻衣料以肩披、边线和双扣周围特征核对。58 个匹配均落在相同原画像素坐标，最终独立裁框为 `[467,891,633,1147)`。

增量分为固定肩下躯干、腰部与门襟、后摆与内衬、随解剖左腿行网格运动的近腿根。每组有衣料和接缝两层。后摆画在腿层后方，腿根画在前衣片后方。固定内衬在近腿根接缝下延伸 5 px，使用同一注册供体。既有右腿专属腿带随远右腿网格绘制。

静止时八层不贡献像素。袖手有效像素的 Alpha 直方图为 252×10、253×17,630、254×2,143。强制在其下方加入不透明供体的阳性对照改变 19,783 个像素的 Alpha，峰差为 3。中性直通 RGBA、透明 RGB、PSD 重开合成和 GPU 预乘 RGBA 全幅零差。显露按摆臂量连续求值。

## WebGL2 验收

| 项目 | S04 实测 |
| --- | --- |
| 相位 | 中性 1，独立摆臂 257，D36 起步、稳态、刹停各 257 |
| A128 缺件 | 独立摆臂及行走合计 1,605 → 0 px，单计行走 1,487 → 0 px |
| 闭孔和保护 | 新增 4／8 邻域闭孔均为 0，保护区变化为 0 |
| 近左臂 | 腕手链末端横移 −7.938／+7.897 px，肩根无位移，最小三角面积比 0.89925 |
| 世界脚锁 | 最大残差 1.78×10⁻¹⁵ 原画 px，−36 px 根位移对照 A128 零差，预乘通道峰差 1 |
| 状态控制 | 停稳恢复中性，暂停保持帧遮罩和网格上传均为 0，旧 generation 结果拒绝 |
| 图像 | 两档浅深底以浏览器实际绘制输出，另有原画局部与逐相位数据 |

组合 profile `QIGUANG-C03-R09-FULL-BODY-D36` 以相同 LOCO 包驱动每帧的上下半身。预览提交旧视角停稳帧后，才用新视角的登记足底重建两足锚点。角色身份与世界根位置贯穿两侧。方向切换显示静态侧视图。远臂、独立肩胸、头颈、衣摆和饰件自主动态，以及连续转身均待后续绑定。S05 的 D48 组合、髋膝踝、重心和足底滚动留待下一阶段。D16 两方向、R02-A/B 与 R08 独立预览继续由各自入口提供。

## 本机复跑

使用 [R05 的本机依赖与路径约定](r05-acceptance.md)，另外需要 OpenCV。输出目录应是新目录。长测使用实际纹理、网格和遮罩，记录浏览器绘制提交、帧时间、Chrome 各进程 CPU/RSS、系统范围 AGX 指标及结束清理。无真实屏幕呈现证据。无头 Chromium 的停帧和恢复验收通过可控的 Page Visibility 事件。

```sh
"$STUDIO_PY" adapters/webgl2/r09_s04_registration.py "$S04_GEMINI_PNG" "$R04/assets" "$R09/s04-registration"
"$STUDIO_PY" adapters/webgl2/r09_s04_upper.py "$R04/assets" "$R09/s04-gpu" --registration "$R09/s04-registration"
"$STUDIO_PY" adapters/webgl2/r09_full_body.py "$R04/assets" "$R09/s04-registration" "$R08/S05-frozen"
"$STUDIO_PY" adapters/webgl2/r09_full_body_check.py "$R04/assets" "$R09/s04-registration" "$R08/S05-frozen" "$R09/control"
"$STUDIO_PY" adapters/webgl2/r09_full_body_soak.py "$R04/assets" "$R09/s04-registration" "$R08/S05-frozen" "$R09/soak.json"
```

完整纹理、PSD、原画、实际视频与逐帧报告存放 SSD1。脱敏复核包只包含验收数据、公开用摘要和复跑说明。生产 Renderer 继续使用既有接入。DeepSeek 保留 P0，H01 继续独立推进，OD-010、OD-011、OD-012、OD-015 继续开放。
