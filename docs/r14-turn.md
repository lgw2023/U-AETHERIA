# Avatar Studio R14 · 栖光 C03 90° 转身试片

R14 从 R13 `c24220132a8b9f653c4719f2dcdd4d1028cda5c6` 开始。R13 复核 ZIP 的 SHA-256 为 `86d220185cd898d9901947708a61b520abf4c9207998faddc3c3c6c9215e6e66`。正式组合为 `QIGUANG-C03-R09-FULL-BODY-D36`。R11 与 R12 的独立标签继续提供回退。

## G01 注册

本机核对原生 Gemini 工单 `QIGUANG-C03-TURN-FRONT-RIGHT45-G01-R01` 的 1086×1448 RGBA 原件。文件 2,298,909 字节，SHA-256 为 `274d904130ea47c481f60b038ad5fc976049ae7b01fa4ac52c63aa1166b42a21`。E02、G01、S05 的 A128 主体高分别为 1240、1241、1241 px，均为一个前景连通体。

浅深底检查可辨认同一面容、金色虹膜、发型、双扣、衣料金边和右腿带。G01 比 E02 更明显地露出近右耳。远眼偏窄，左侧星饰只露外缘，双袖手与双靴均可见。肩、髋、膝、踝、腕、鞋底、两眼、鼻口和金饰分别登记。髋根藏在衣料下，部分膝踝位置和不可见侧的标注属于推定。S05 的远肩、肘腕、远眼和左星饰在原片中不可见。

G01 采用原画锚点 (576,1326)，两足独立注册为 R=(515,1326)、L=(637,1316)，近／远深度采用 ±48.6 参考 px 代理。R13 共同足位在 45° 的预期横向间距约 105.702208 px。G01 原画像素间距 122 px，原始差为 16.297792 px。按 A128 高度归一化后差约 16.200 px。

以 E02 和 S05 的同名点拟合正交投影，鼻口、近眼和下巴允许共享横向偏差时得到 41.0° 与 7.89 px RMS。固定原点时为 37.4° 与 8.11 px RMS。肩胸和腿链的拟合对中心偏差及遮挡假设敏感。G01 作为名义 45° 的中性美术键使用，实际头身角度继续保留候选状态。预览采用身体世界 yaw、随时可单独给定的头部局部 yaw、各脚的运动和接触 yaw、部件局部形变以及每视图投影注册。G01 的中性足位与深度仅进入预览注册。R13 的世界落点规划仍来自原有四方向 profile。

## 共同部件与绘制

[三视角登记](../adapters/loco/profiles/c03-r14-correspondence.json)与 [R13 双靴登记](../adapters/loco/profiles/c03-r13-right-boot.json)提供原件坐标。头面、前后发、呆毛、左星饰共用一个头部网格。胸肩、门襟、双扣、短裤和前摆共用躯干网格。双袖手、后摆及内衬、双腿与右腿带、左右靴体与靴口各有绘制归属。衣料和发饰细项在共同表面内保留语义，若干细项仍需独立描边或遮挡掩码。

实际裁片由 E02 已登记图层、S05 原始像素归属、G01 可见边界与靴片得到。R08/R09 的肩躯、腰襟、后摆内衬、近侧右髋、远左腿和远左靴来自已核验侧视包。远左袖在 G01 可见，在 S05 处隐入躯干后方。近侧画材始终来自其解剖侧。

[通用绘制器](../adapters/loco/multiview.py)按三角网格逆映射到各局部纹理。轮廓用签名距离场连续插值。几何对应以手工地标为主，局部 UV 残差梯度有界。所有关键视图由相同绘制路径求值。A128 主体的 RGBA 和遮罩逐像素复现。整幅的边缘微量 alpha 变化最大为 2/255。

[动态绑定](../adapters/loco/turn_body.py)接收 R13 的足位与 yaw。靴体投影依足自身 yaw。髋、膝、靴口独立登记。由靴口目标求两节腿链，记录关节范围、腿网格最小面积和双支撑。原画的画面底行偏移与世界地面分开记录。

## 验收范围

四步 1.36 秒的两个方向均有全身实绘，另有左右起步脚及六步对照。浅深底 MP4 使用 60 fps 输出实际相位，首尾各额外停留约 0.24 秒。CPU 求值耗时按帧记录。当前证据属于离线实绘和实际画布提交，实时帧率与画面自然度尚未通过。

中性序列检查 0°、22.5°、45°、67.5°、90° 和其余密集相位。发梢、远眼／侧脸、肩袖及后摆还会出现重影、形变或异常透明缝。22.5° 附近优先检查肩袖和金边对应。中后段优先检查远眼遮挡、左星饰、发梢、裙摆和靴口。逐帧证据记录 4／8 邻域闭孔与非预期岛屿，区分原画发环和衣装区域异常。可见结构尚不足以冻结为全身候选。原画缺件与工程失配的定位可见本轮失败区记录。

实际控制在同一浏览器画布提交三视角实绘和 R09 注册 WebGL2 步态。回读记录 Idle → Turn、Walk → Brake → Turn、Turn → Idle、转后续播、暂停恢复、隐藏、连续方向请求、Stop、旧 generation 拒绝及策略撤销。控制通过范围为独立 Studio 渲染入口。R09 正式入口使用原静态切向。DeepSeek 继续 P0，H01 继续独立美术轨道。OD-010、OD-011、OD-012、OD-015 保持开放。

## 本机复跑

使用 [R13 环境](r13-turn.md)和已有的 OpenCV、Playwright、Chrome 与 ffmpeg。在 SSD1 上创建新证据目录。前序 R08 包用其 `registration-d/package` 文件树，R09 右向步态用 `S05-frozen`。

```sh
export PYTHONPATH=".:adapters/loco:adapters/webgl2:$LOCO"
export PYTHONDONTWRITEBYTECODE=1
"$STUDIO_PY" -m adapters.loco.r14_calibration "$E02_PNG" "$G01" "$S05_PNG" "$OUTPUT/calibration.json"
"$STUDIO_PY" -m adapters.loco.r14_witness \
  "$FRONT_BUILD" "$SIDE_BASELINE" "$G01" "$R08_PACKAGE" "$OUTPUT/full" --comparison
"$STUDIO_PY" -m adapters.loco.r14_controls \
  "$FRONT_BUILD" "$SIDE_BASELINE" "$G01" "$R08_PACKAGE" "$R04/assets" \
  "$S04_REGISTRATION" "$S05_FROZEN" "$OUTPUT/control"
"$STUDIO_PY" scripts/local_checks.py --output-parent "$OUTPUT/checkout"
```

原画、PSD、所有纹理、双向样片和逐帧证据保存在 SSD1。Google Drive 复核 ZIP 使用脱敏摘要。
