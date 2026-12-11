# Avatar Studio R06

## 双向 D36 离线冻结

R06 自 R05 提交 `ab0975b54bc9b070a0bc425467630b657f292662` 建立。R05 复核包的 SHA-256 为 `e0482362eba54a019064d4499e2c4419dc67c559b310cfc9c60134b78c413030`。

| Profile | 解剖先行足 | 中段周期 | 起步／稳态／刹停行程 | 186×248 速度 |
| --- | --- | --- | --- | --- |
| `S04-R06-PRACTICAL-D36` | 右 | 0.75 s | 9／36／9 px | 8.220994475 px/s |
| `S05-R06-PRACTICAL-D36` | 左 | 0.75 s | 9／36／9 px | 8.220994475 px/s |

D36 每视图登记一个实用速度档，双向分别绑定冻结层、接触锚、D16 基线 profile 和原生门禁。D16 继续提供原来两个速度档。两套配置均使用同一绝对时间 LOCO 路径。S04 D36 的 G02 仍使用原注册 PNG 和绘序，显露强度取左右腿条件中的最大值。S04 D16 仍仅由解剖左腿抬升触发该增量。

`adapters/loco/profiles/s04-d36-gates.json` 与 `s05-d36-gates.json` 登记本机验收轨迹摘要。每方向三段分别取 1,272 个相位，结构缺口及 Alpha 128 的新增 4、8 邻域闭孔为零。两方向的每只脚长程落地 12 次，含 30/60 Hz 时间点。非均匀时步在命令和阶段边界收敛到相同状态。起步中停止完成已承诺落点，连续刹停回到原画中性。双向等距往返经中性确认切换视角并重绑双足，世界根由 0 到 −54，再回到 0 原画 px。正式 D36 初始化时回读 D16 基线、原生门禁及增量身份。

## S04 实时

S04 预览使用 24 个本视图独立注册层和 G02 增量。每侧使用自己的行权重和鞋底锚点。通用 Mask Recipe 从原画有效 Alpha、当前位置的覆盖损失、随动曲线和保护跨度实时求值。浏览器加载静态纹理与规则，接收当前 LOCO 的时间、双足、世界根及 generation，沿用通用 WebGL2 网格和分区上传。实时预览包内只有注册纹理、绑定和遮罩规则。原生栅格用于单独的验收对照。

S04 离线共享图集会对当前栅格边缘重新分配分件像素。实时路径由各注册层独立采样，私有报告保留逐张原生遮罩的原点与字节差异。实时门禁检查最终 GPU A128、固定保护区、G02 强度、足部几何、世界根、停止像素、暂停零上传和失效请求拒绝。S05 继续执行原生遮罩逐字节比对。GPU 样片按 186×248、372×496 及浅深底输出，画面在本机浏览器绘制并回读。R05 的 1,800.038 秒长驻证据沿用。

## 上半身工单

`Qiguang-C03-UPPER-G01-R01` 已由 Gemini 网页接单。输入参考从本机冻结 S04/S05 原画及本侧注册素材重建，与 R05 私有包中的参考逐字节相同。实际提交的是一张总板、两张干净裁图、两张显露缺区图及完整提示词。

网页先返回一张六格合板，仍包含应移开的近侧袖手及棋盘样底纹。后续 S05 返回一张单视图底稿，涉及整片轮廓和原有服装表面。网页预览可见，原件落盘及独立透明分层尚待验证。现阶段袖手仍沿用冻结原位，`planUpperBody()` 通道仍作为规划记录。S05 D36 的真实近臂反摆需先能验证候选原件、覆盖缺区及原位恢复。之后验证 S04，再将 D48 用作表现对照。独立髋膝踝和足部滚动留待全身动作接入后做局部可行性实验。

## 本机复跑

沿用 [R05 复跑环境](r05-acceptance.md) 的 Studio Python、LOCO、Chrome、Node 及 ffmpeg。在 R06 checkout 运行以下命令，每组使用新的证据目录。真实参考与完整证据留在本机。

```sh
export PYTHONPATH=".:$LOCO"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$R06/dense" "$R06/controls"
"$STUDIO_PY" adapters/loco/r04_dense.py "$R04/assets" "$R06/dense" --gait d36
"$STUDIO_PY" adapters/loco/r04_controls.py "$R04/assets" "$R06/controls" --gait d36
"$STUDIO_PY" adapters/loco/r04_visual.py "$R04/assets" "$R06/visual" --gait d36
for view in s04 s05; do
  for gait in d16 d36; do
    "$STUDIO_PY" adapters/webgl2/r05_live.py "$R04/assets" "$R06/live-$view-$gait" --view "$view" --gait "$gait"
  done
done
R03_S04_TRACE="$R03_CHECKOUT/evidence/s04-controls-g02.json" \
  "$STUDIO_PY" scripts/local_checks.py --output-parent "$R06/checks"
```

加 `--serve` 可打开本机单视图预览。省略 `--gait` 进入独立 D16 入口。正式生产 Renderer、P0 DeepSeek、H01 美术支线及 OD-010、011、012、015 仍由各自既有路径管理。
