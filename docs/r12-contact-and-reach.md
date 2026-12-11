# Avatar Studio R12 · 双向足部滚动和髋膝实验

R12 从 `2ed80fb39998d0df61c5a124ba6354524e38183d` 继承 R11 独立冻结 `avatar-studio-r11-s05-d36-feet-v1`。正式组合继续使用 `QIGUANG-C03-R09-FULL-BODY-D36`。R12 在独立 Studio 入口上使用两套冻结登记、一个 LOCO 时钟、一条世界根轨迹和同一 generation 序列。换向先提交旧视图中性帧，再重建新视图接触锚点。画面切换静态侧视图。

## S04 独立接触资产

[鞋底 v1](../adapters/loco/profiles/s04-r12-sole-v1.json) 登记六张 LOCO-R02-B PNG 的摘要、原画原点、A128 行段、逐列底点、支撑凸包及切线事件。左靴 13,516 像素，接触区间 [441,485)。右靴 14,339 像素，接触区间 [449,504)。两侧中性底行 y=1322，世界 Y=0。脚跟为正角度，前掌为负角度。S04 D36 稳态的近左脚跟落地后转平掌，远右前掌离地；完整摆动中段采用 ±1°。与相邻滚动无关的摆动端点保留 12% 中性段，避免近脚在刹停贴地时使已登记的远脚显露改变。

[踝及靴口 v1](../adapters/loco/profiles/s04-r12-ankles-v1.json) 使用各自靴管和靴口重叠区设踝点。鞋面和支撑边缘随踝刚性转动，靴口顶部渐回登记胫部运动。G01 保持原有显露下限，候选增加由相对转动驱动的补充显露，G02、衣摆、袖手保护和远右腿带沿用 R09 登记。零角度和零运动时比对全部 RGBA 以及袖手供体零不透明度。S04 和 S05 各自的审计会分开记录完整材质、使用剪裁后的隔离材质，以及按真实绘序最终贡献的 Alpha。合成见证输出相邻相位、剪裁前后底行、前景图层归属和相对 R09 新增的底行缺口。

## S05 连续髋膝

[几何求值](../web/constrained-leg.mjs) 用各腿的二维推定骨长和弯曲分支，将髋点允许圆盘转换为可达髋踝距离，再转换为膝屈区间。先在区间内贴近请求膝角，再把偏好的髋点投影到与髋角范围相交的可行圆弧。踝端直接使用原有 LOCO 目标和 R11 刚体鞋底滚动。模型远离完全伸直，目标超出髋移或膝角限制时返回原因。

[实验参数 v1](../adapters/loco/profiles/s05-r12-flex-v1.json) 记录右髋 4 px 和 8.5 px 配置，以及左腿独立的材质权重。双腿实验各用 4 px 髋圆盘、独立的膝分支和材质权重，保留同一登记身体根和原轨迹。右侧 8.5 px 版本的局部骨盆分量是推定关节坐标的一部分。双腿试验的共同骨盆位置固定。支撑足在所有实验中仍由原足部运动锁定。D48 复查继承的精确异常点，保持独立。

## 本机复跑

先按 [R05 本机环境](r05-acceptance.md) 设置 `STUDIO_PY` 和 LOCO。以下变量分别指向已核对的 R09 S04、R08 S05 登记及新的 SSD1 证据目录。

```sh
"$STUDIO_PY" adapters/loco/r12_sole.py "$R12/sole"
node adapters/loco/r11_contact_check.mjs adapters/loco/profiles/s04-r12-sole-v1.json
for roll in 2 4; do
  "$STUDIO_PY" adapters/webgl2/r11_feet.py "$R04/assets" "$S04" "$R12/s04-$roll" --view s04 --roll "$roll" --controls
  "$STUDIO_PY" adapters/webgl2/r12_preview_check.py "$R04/assets" "$S04" "$S05" "$R12/live-$roll" --roll "$roll"
done
"$STUDIO_PY" adapters/webgl2/r12_preview.py "$R04/assets" "$S04" "$S05" --roll 2
"$STUDIO_PY" adapters/loco/r12_reach.py "$R04/assets" "$R12/reach"
"$STUDIO_PY" adapters/webgl2/r11_feet.py "$R04/assets" "$S05" "$R12/strict" --constrained --right-leg-weight .35
"$STUDIO_PY" adapters/webgl2/r11_feet.py "$R04/assets" "$S05" "$R12/local" --constrained --right-leg-weight .35 --hip-limit 8.5 --controls
"$STUDIO_PY" adapters/webgl2/r11_feet.py "$R04/assets" "$S05" "$R12/paired" --both-local --controls
"$STUDIO_PY" scripts/local_checks.py --output-parent "$R12/checks"
```

工作坊使用现有私人纹理和本机 Chrome 的 WebGL2 Metal 路径。两种显示尺寸各录制一份浅、深底并排的实绘样片。完整原画、PSD、纹理、逐帧记录和样片保留 SSD1。
