# Avatar Studio R04 验收与本机复跑

R04 延续独立 Avatar Studio 仓库提交 `9b2cfe274d280d6a563f55fb8777684c7b13ca58`。本机 R03 ZIP SHA-256 为 `8fe97f2c9897160966a677645e9a7136eeda0521df16026ba5f68409f46b0e9a`。LOCO-R02-B 复核 ZIP SHA-256 为 `b5ea4f2c2673ac8cc9c3fbe1aaf0b20a12d10bbd2bfa862fd34c3f445a40c593`。

## 双向离线冻结

| Profile | 视角与起步脚 | 起步／稳态／刹停抬脚 | 增量 |
| --- | --- | --- | --- |
| `S04-R04-NATURAL-D16` | 向左，解剖右腿先行 | 6／7／9 原画 px | `S04-G02-lining-overlap-v1` |
| `S05-R04-NATURAL-D16` | 向右，解剖左腿先行 | 9／9／9 原画 px | `S05-G03-far-skin-overlap-v1` |

两方向均以 4／16／4 原画 px 起步、匀速、刹停。低速和高速每个稳态周期为 145/60 秒、87/60 秒，起步与刹停各占半个周期。起步中收到停止指令时，脚先完成已承诺的落点，再走有效刹停段。视角切换需要当前 generation 的 Idle 帧已提交，随后按新视角登记双足锚点。两次换向实测保持舞台世界根，等距往返后回到初始中心。换向呈现为静态视角切换。原 R02-A 8 px、R02-B 两个 16 px profile 仍可独立回退。正式生产 Renderer 延用现有接入，OD-010、OD-011、OD-012、OD-015 继续开放。

两份 profile 绑定冻结工程输入、原冻结清单、增量 PNG 及其 provenance、验收记录。S04 的 R03 G02 临时构造已成为独立注册 PNG，采用冻结后衣摆内衬，逐像素下移 2 px，随近左腿抬起显露，画在原内衬下方。S05 直接使用 `S05-R02-B-D16-C2-V05` 基线和已注册的远左腿 G03 皮肤，按原试片方法取样，仅延长底部四行。它随远左腿行变形，在画面坐标按冻结中性 A128 裁切，使用水平与垂直分离的较大显露量，置于冻结层最下方。增量 PNG、注册坐标、供体散列、逐行映射、绘序和显露条件见本机 `assets/`。24 个 S04、30 个 S05 原图层均由原冻结清单逐件校验。

| 检查 | S04 | S05 |
| --- | --- | --- |
| 起步／稳态／刹停密集相位 | 1,272／1,272／1,272 | 1,272／1,272／1,272 |
| 结构缺口、新增 4／8 邻域闭孔 | 0／0／0 | 0／0／0 |
| 原画支撑足世界锁最大误差 | 5.82e−14 px | 6.03e−14 px |
| 原画支撑足栅格中点最大误差 | 0.59838 px | 0.46801 px |
| 起步前和刹停后全幅 RGBA | 冻结中性零差 | 冻结中性零差 |
| 长程落地 | 低、高档各 12 次／脚 | 低、高档各 12 次／脚 |

7,632 个密集相位均检查鞋底目标、穿透、旧足印残留、遮挡、专属腿带与冻结保护区域。原生控制回归为 12 个场景 7,992 帧，另有双向切换 62 帧。长程覆盖 30 Hz 和 60 Hz 时间点，落地间距包括 8 px 和 16 px。其余场景覆盖暂停恢复、起步中早停、后段晚停、中途变速及非均匀时步。纯规划以两套不等时步各执行 17,600 个常规刻度，并在命令和段边界复核状态、接触锚点和速度。

本机 `visual/` 包含两方向、两档速度、186×248 和 372×496 的浅深底样片。S05 的增量遮挡补检覆盖 438 个相位。最多有 245 个原画像素变化，原结构缺口外最多 229 个。逐层合成检查显示新增搭接未覆盖不透明前景，也未超出中性 A128。合成 Alpha 四舍五入达到 255 的位置仍有最多 2 个边缘像素变化。抽查三个阶段差异最大的接缝局部和两档全幅浅深底，变化位于羽化边缘与皮肤交叠处。

## 通用形变实验

S05 的 30 张实际注册纹理和 G03 增量进入独立 WebGL2 实验。9 个裁片用分段线性行网格、固定 UV、逐顶点关节权重形变。11 个靴体／靴口裁片按对应解剖足部刚性平移。右腿专属腿带沿解剖右腿行网格变形。具身数据来自同一个 LOCO 规划器，浏览器验证 generation、视角、世界根和双足目标，通过原有 `PoseEvaluator` 提交形变。绘序和透明合成保留，原生遮挡和隐层曲线由独立 S05 适配器提供为帧级透明遮罩。独立 WebGL2 适配器把这些遮罩按目标坐标采样，腿形变仍由通用网格求值并由 GPU 绘制。

Chrome／ANGLE Metal（Apple M4）检查了 147 个相位。中性预乘 RGBA 和 A128 轮廓零差，刹停后回到 GPU 中性，保护上半身零变化。几何检查中靴底目标误差为 0，行网格顶点残差低于 3e−13 原画 px。动态 CPU／GPU 对照的 A128 差异峰值为 5 px，新增 4／8 邻域闭孔均为 0。另验证根平移实际进入渲染，整数 16 px 样本的预乘通道最大差 1，A128 一致。实验已覆盖真实双腿链、原画靴片、腿带和多层遮挡。独立的动态遮罩生成、另一视角的通用适配和上半身运动仍待后续开发。

## 扩步与美术输入

| 步幅 | 高速 186 px 宽预测 | 高速 372 px 宽预测 | 实际素材拓扑初筛 |
| --- | ---: | ---: | --- |
| 16 px | 1.89 显示 px/s | 3.78 显示 px/s | 两方向三段均合格 |
| 20 px | 2.36 显示 px/s | 4.72 显示 px/s | S04 稳态 6 个失败相位，S05 通过初筛 |
| 24 px | 2.83 显示 px/s | 5.67 显示 px/s | S04 稳态 7 个失败相位，S05 通过初筛 |

每条扩步试验各段扫描 146 个相位，只扩水平行程并维持既有节奏和抬脚。高速档每秒约 1.38 步，起步与刹停各 0.725 秒。186 px 宽时 9 原画 px 抬脚约为 1.54 显示 px，372 px 宽时约为 3.08 px。大尺寸中靴口与鞋底的交错更清楚，小尺寸主要由步序和轮廓变化体现。S04 现有裁片的稳态接缝先达到边界，S05 仍需完整原生门禁。正式步态的腿链采用髋部到靴口的行权重，膝部没有独立旋转自由度，刚性靴在踝角 0° 下保持原鞋底。身体重心沿既有世界根水平移动。骨盆局部重心转移与近侧袖手反摆仍缺连续遮挡验收，沿用现有冻结上半身。20／24 px 均留在诊断范围。

DeepSeek 继续使用 P0 身份。R03 核验得到的 Gemini 可直接参考集合为空，七层预绑定、2400×1870 参考板、提示词和 12 件注册清单留在已有私有目录。H01 的 R06 身份板与九头身比例引导图已登记为独立美术生产输入。将来进入通用形变仍需冻结裁片、注册锚点、绘序和逐件授权记录。现有 H01 美术选择继续有效。新增付费 API、采购、托管计算和 Gemini 绘画均为 0。

## 复跑和分发边界

在本机完整 R04 checkout 中设置下列变量。Studio Python 依赖见 `requirements.txt`，LOCO 原生依赖见其 `requirements.lock`。WebGL 见证还需本机 Chrome、Playwright Python 与 ffmpeg。使用当前账户的 loopback 工作坊即可执行。

```sh
export LOCO=${SSD1}/Qiguang-C03-LOCO-R02-B
export R04=${SSD1}/U-AETHERIA-Avatar-Studio-R04
export PYTHONPATH=".:$LOCO"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$R04/recheck/native"
python adapters/loco/r04_assets.py "$R04/recheck/assets"
python adapters/loco/r04_dense.py "$R04/recheck/assets" "$R04/recheck/native"
python adapters/loco/r04_controls.py "$R04/recheck/assets" "$R04/recheck/native"
python adapters/loco/r04_visual.py "$R04/recheck/assets" "$R04/recheck/visual"
python adapters/loco/r04_stride_probe.py "$R04/recheck/assets" "$R04/recheck/stride"
python adapters/webgl2/r04_leg_chain.py "$R04/recheck/assets" "$R04/recheck/leg-chain"
python "$LOCO/tools/replay_b.py"
R03_S04_TRACE="$R03_CHECKOUT/evidence/s04-controls-g02.json" python scripts/local_checks.py --output-parent "$R04/recheck"
```

C03 回归用 R02 私有 `c03-r02/input/recipe.json` 及其 81 张原素材。先运行 `python scripts/c03_mesh.py "$C03_INPUT/recipe.json" "$R04/recheck/c03"`，再运行 `python adapters/webgl2/c03_mesh.py "$R04/recheck/c03/build-a/current" "$R04/recheck/c03-visual"`。R02-B 回归从 3 个原 profile 各复跑 24 帧，验证 72 份代表相位的原像素哈希。R03 的异步单任务在途与退休机制仍由原 Node 测试覆盖，另可使用上面的真实 S04 轨迹执行 282 帧输入回放。沿用 R02 已留存的长驻记录。

脱敏 ZIP 可用 Python 3.13 执行 `python -m unittest discover -s tests -v`，用 Node 执行 `node --test tests/*.test.mjs`，使用 `python scripts/local_checks.py` 重跑合成夹具和工作坊。原生 LOCO 入口需要经校验的 `frozen-s04/`、`frozen-s05/`、`data/`、`loco2/` 和 `tools/`。私有坐标和装配脚本 `adapters/loco/r04_assets.py`、`adapters/loco/s04_backing.py`、`scripts/c03_mesh.py`，DeepSeek 本机构造入口及所有真实纹理、PSD、完整运动轨迹、遮罩、样片留在 SSD1。复核包记录私有入口与关键证据的散列。Studio 通用源码使用 Apache-2.0，LangCore 探针及其源码单列 AGPL-3.0-only。
