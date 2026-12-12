# Avatar Studio R15 · 栖光 C03 多视角试片

R15 基于 `3f7c2620529e5495c28eba38f98cfb377a27469b`。R14 复核 ZIP SHA-256 为 `e7957bed82f9c477fe787b074aeedf652ae09e3f31a589434002efe26d301837`。正式组合为 `QIGUANG-C03-R09-FULL-BODY-D36`，R11 和 R12 继续从各自独立标签回退。

## 美术与姿态

[多视角 Recipe](../adapters/loco/profiles/c03-r15-multiview.json) 保留 E02、G01、S05 三个正式注册端点。世界身体 yaw 沿用 R13。R15 分别求值头部实际局部朝向、头部材质视角、躯干材质视角和腿部视角。G01 为名义 45° 美术键。头、躯干和腿的材质映射是有序分段映射，经过原注册端点。R14 的代理拟合及其平移敏感性记录在原校准报告。足部独立接触 yaw 和脚锚由世界规划提供。靴口宽度及中心进入胫部下端形变，同一只脚的髋膝踝链和靴口对齐。

头部图集登记皮肤、两只解剖眼及睑缘、鼻口、前发、后发、左发饰与呆毛的互斥源所有权。E02 眼部和发束使用已登记 C03 原图层识别归属。脸及其邻接材质仍共用主头部网格。远眼区域使用已覆盖的侧向脸／发面作为遮挡候选。侧向样本缺少有效覆盖时保留已有表面。呆毛拥有独立网格和注册根部。

原生 Gemini 工单 `QIGUANG-C03-R15-HEAD-R67-G02-R01` 返回一张 1752×2336 RGBA。头面回件接近 S05 的轮廓，选用其中可独立注册的呆毛作为 67.5° 局部材质键。其裁片使用原件散列、供体遮罩、投影比例和冠部接点登记。整头身份、既有视图和原画散列仍由 E02、G01、S05 约束。

袖根、胸肩和前摆采用共同目标网格及同一次预乘纹理采样。双扣、袖口和下摆分别由同一源坐标注册贯穿。后摆仍在腿后独立合成，正面内衬使用已有 E02 RearHem 和 RearGusset 底层。远袖的 E02、G01 所有权可从图集和 R14 原始裁片追踪，侧视区缺少 S05 远袖展开材质和独立遮挡绑定。近侧后内衬及双腿使用已经登记的 R08/R09 资源。画质结论根据完整帧及局部图集的实际贡献给出。

## 本机实证

五组 R14 裁框属于 564×728 舞台坐标，采用半开像素范围。复跑保存空洞、图层 RGBA、合成后 Alpha 贡献、二维网格输入输出及捐赠像素。在源画尺度单独核对关键键身份。正面、45°和 90° 邻域的通道差量测与其他阶段使用同一栅格求值入口。衣摆与腿间合法负空间以已登记形状和本机画面核对。自动下身闭孔统计同时保留待归因的分量。

真实控制使用 R09 WebGL2 步态和独立的 `registered-triangle-raster` 转身画布提交。60 fps 浅深底视频另用浏览器 1× 播放验证。画布结果依读回、播放结果依视频回调记录。全身美术验收以五处历史问题、稠密视角、动态缺口和双向实际观感决定。

若迁移到实时 GPU，现有接口包括每帧姿态、局部材质 yaw、舞台平面坐标与三角索引、像素中心 UV、预乘 RGBA、共用轮廓与显示顺序。先测 GPU 上的三角覆盖、精确关键键、供体遮挡和真实提交耗时，再与 CPU 帧的 A128、逐通道差、世界脚诊断及 matte 播放对照。生产组合依旧使用原有静态切向。DeepSeek 为 P0 默认，H01 是独立美术轨道。OD-010、OD-011、OD-012、OD-015 继续开放。

## 复跑入口

环境变量参考 [R14](r14-turn.md)。`G02` 指向保存的原始 Gemini PNG，`HISTORY` 指向 R14 的 `final` 目录，`OUTPUT` 是新的 SSD1 目录。

```sh
"$STUDIO_PY" -m adapters.loco.r15_review "$FRONT_BUILD" "$SIDE_BASELINE" "$G01" "$R08_PACKAGE" \
  "$HISTORY" "$OUTPUT/regions" "$G02"
"$STUDIO_PY" -m adapters.loco.r15_witness "$FRONT_BUILD" "$SIDE_BASELINE" "$G01" "$R08_PACKAGE" \
  "$OUTPUT/full" --comparison --head-reference "$G02"
"$STUDIO_PY" -m adapters.loco.r15_acceptance "$OUTPUT/full" "$HISTORY/full" "$OUTPUT/acceptance.json"
"$STUDIO_PY" -m adapters.loco.r15_controls "$FRONT_BUILD" "$SIDE_BASELINE" "$G01" "$R08_PACKAGE" \
  "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN" "$OUTPUT/control" --head-reference "$G02"
"$STUDIO_PY" -m adapters.loco.r15_playback "$OUTPUT/full" "$OUTPUT/playback"
"$STUDIO_PY" scripts/local_checks.py --output-parent "$OUTPUT/checkout"
```

原件、图集、视频和逐帧验收保存在 SSD1。可转发的 Drive 包使用脱敏工程结果。
