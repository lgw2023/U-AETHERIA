# Avatar Studio R11 · S05 D36 鞋底滚动与髋膝试验

本轮以 R10 `7d8a9fc260893cc2ca050b7e5405e846ac307738` 为基线，继承 R09 正式组合及独立回退。S05 D36 原步幅、周期、两脚轨迹和世界根继续由 LOCO 提供。R11 作为单独的 Studio 验收入口复用已登记纹理与 R09 近臂反摆。

## 真实鞋底

[接触资产 v1](../adapters/loco/profiles/s05-r11-sole-v1.json) 保存 11 件输入 PNG 的登记坐标和 SHA-256、双侧 full_reveal 合成的 A128 行段、逐列底点、下方支撑凸包和零角度接触区。原画像素中心为整数，GPU 纹理边坐标加 0.5。世界锁由 LOCO 契约的 1241 px/角色身高换算。右靴 y=1322 和左靴 y=1313 是各自投影偏置，世界地面均为 Y=0。

| 靴体 | A128 像素 | 中性底行与范围 | 首次脚跟交接 | 首次前掌交接 |
| --- | ---: | --- | --- | --- |
| 右 | 14,415 | y=1322，x 600 到 650 | −2.290610°，(600,1322) → (575,1321) | +7.125016°，(650,1322) → (658,1321) |
| 左 | 13,016 | y=1313，x 636 到 654 | −2.436648°，(636,1313) → (589,1311) | +2.290610°，(654,1313) → (679,1312) |

`rollSole` 根据鞋底凸包的切线角选出活动支点。新点在切换角度继承刚体位置，上一接触点退休。相同角度反向滚动可重用同一组锚点，零角度精确给出单位变换。曲线在凸包交接与中性位置分段缓动，使切换时的瞬时局部角速度归零。几何扫描用完整凸包与逐列底点，原平掌参考点仅用于零角度对接及世界投影偏置。

## 联合步态

[动作参数 v1](../adapters/loco/profiles/s05-r11-motion-v1.json) 记录试验设置。步态控制包提供 LOCO 已有相位、双支撑区及摆动相位。稳态中间的双支撑使用右脚跟落地后回到平掌、左前掌滚动后离地。两个角度分别在接触边界和摆动端点交接。单支撑的支撑脚保持平掌，起步、周期首尾和刹停的边界以平掌过渡。双踝摆动在中央选用 ±1° 内部极值，接近相邻双支撑端的角度随已验证档位。保持原靴口、靴管与腿带的材质归属，复用 R10 右靴相对靴口位移触发的定向显露和左靴登记显露。未被定向显露的区域使用 R09 材质。

试验逐相位记录已应用的 GPU 矩阵、活动点世界误差、几何高度、两组独立 GPU 回读和成片覆盖。完整靴体回读打开接触资产所用供体，正常显露回读应用实际遮罩；正常远脚基线可能缺少最后一个投影像素行。摆动中段必须有正几何和正 A128 栅格间隙。靠近 LOCO 摆动端点且原始抬高小于 1 px 时，若几何间隙为正，允许 A128 离散到触地行。两种回读均检查低于地面栅格行的像素。三种时步共用同一绝对时间求值，暂停冻结相位和根，旧 generation 由既有绘制入口拒绝。

## 右髋膝

以推定的中性髋、膝、踝作为原始锚点。用两段投影骨长和指定连续膝屈曲线求髋踝距离，沿目标方向推导髋补偿，在固定弯曲分支重建膝。髋位移、骨盆位移与角范围独立判定，超出范围返回 `joint-limit`，脚锁目标继续独立求值。零位直接回到原始四点。

参与新权重的是右腿皮肤、右腿带及胫末。权重从髋根保护段开始渐入，于膝点附近混合两段骨骼，到靴口附近平滑恢复登记胫部运动。短裤、衣摆、髋根供体和上半身保持既有登记；保护段的显露采样复用登记规则。股胫的遮罩位移来自实际变形网格的逆映射。4 px 髋限位与 8.5 px 局部权重试验各自保留，后者需要独立复核才可用作正式关节参数。

## 复跑

使用 [R05 本机环境](r05-acceptance.md)。`$R11` 指向 SSD1 上的证据目录，`$S05_REGISTRATION` 指向冻结的 R08 S05 登记。为每次 GPU 见证指定新输出目录。

```sh
"$STUDIO_PY" adapters/loco/r11_sole.py "$R11/sole"
node adapters/loco/r11_contact_check.mjs > "$R11/sole/geometry.json"
"$STUDIO_PY" adapters/webgl2/r11_feet.py "$R04/assets" "$S05_REGISTRATION" "$R11/static-2" --isolated
"$STUDIO_PY" adapters/webgl2/r11_feet.py "$R04/assets" "$S05_REGISTRATION" "$R11/static-4" --isolated --roll 4
"$STUDIO_PY" adapters/webgl2/r11_feet.py "$R04/assets" "$S05_REGISTRATION" "$R11/combined-4" --roll 4 --controls --video
"$STUDIO_PY" adapters/webgl2/r11_feet.py "$R04/assets" "$S05_REGISTRATION" "$R11/flex-strict" --right-leg-weight .35
"$STUDIO_PY" adapters/webgl2/r11_feet.py "$R04/assets" "$S05_REGISTRATION" "$R11/flex-local" --right-leg-weight .35 --hip-limit 8.5 --controls
"$STUDIO_PY" adapters/webgl2/r11_feet.py "$R04/assets" "$S05_REGISTRATION" "$R11/d48-exact" --d48-exact
"$STUDIO_PY" scripts/local_checks.py --output-parent "$R11/checks"
```

专项门禁结果见各目录的 `report.json`，逐帧、局部闭孔坐标和可见像素增减见 `frames.json`。髋膝被拒绝的帧见 `joint-limits.json`。D48 仅复查已知精确失败点及相邻相位。
