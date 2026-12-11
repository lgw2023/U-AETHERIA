# Avatar Studio R05 验收与复跑

R05 从 `1fbf27685c71fb46e169e031d0e729cfd79d31fc` 建立独立工作树。R04 原复核 ZIP 实测 SHA-256 为 `debe181bebd13b41cbf6bd2ec06a0337f15db3c45e9e50e4a719c625e4699067`。S04/S05 两份 `R04-NATURAL-D16` 继续作为冻结离线基线，原 R02-A 和 R02-B 可按原入口回退。未改动的原生密集验证继承 [R04 证据](r04-acceptance.md)。

## S05 独立实时遮罩

| 验收项 | 结果 |
| --- | --- |
| 冻结相位 | 起步、稳态、刹停各 49 个 |
| CPU 遮罩对照 | 15 条显露、3 条接缝，2,646 张遮罩，16,507,131 个 Alpha8 值全同 |
| G03 | 141 个显露相位的角色空间阈值遮罩与强度一致，GPU 中性增量隐去 |
| 中性／停步 | WebGL2 中性预乘 RGBA 和 A128 零差，合法刹停回到注册中性 |
| 动态 | GPU 与原生 A128 差异峰值 5 px，新增 4 邻域和 8 邻域闭孔均为 0 |
| 保护和归属 | 固定保护区零变化，专属腿带沿解剖右腿网格 |
| 世界根与足目标 | 根位移进入实际画面，16 px 平移样本 A128 零差，预乘通道峰差 1。支撑足目标几何误差为 0 |
| 控制 | 实测任意时刻快照、速度过渡、暂停与恢复、正常停止、旧 generation 拒绝、暂停零上传，并通过预览 UI 操作回归 |
| 样片 | 两档 186×248、372×496，分阶段输出 GPU 实际画面及原生对照 |

S05 的离线参考仍保留用于比较。实时路由从 LOCO 发送绝对时间状态，由浏览器独立求值网格、CPU Recipe 和像素覆盖，再由 WebGL2 绘制注册纹理。包内只登记固定素材和 Recipe。动态遮罩不经文件 I/O，也不借用原生合成画面。

R8 槽位尺寸 495×442，分配 218,790 字节，取代原 512×3072 的完整上传。实际更新使用分区脏矩形。一次带同步读回的代表性相位复核中，遮罩 CPU p95 为 4.10 ms，包含构建脏区域为 4.60 ms。上传字节 p95 约 48.8 KB，峰值 61,828 字节。GPU 纹理分配合计 10,068,026 字节，冻结供体 Alpha 51,366 字节。逐帧成本、静态纹理上传、分区上传、网格上传、绘制命令提交与同步读回各自单列在最新复核记录。持续运行记录另记实际起止、Chrome 进程 CPU/RSS、帧数及释放情况。

## 上半身

原画及近袖手逐像素检查、供体可用范围、缺件极值和作业交接见 [上半身图层契约](r05-upper-body.md)。两侧冻结轨迹的反相、接触状态、暂停和刹停已通过上半身运动规划复核。近袖手的连续像素运动等待两侧实际隐藏结构。肩胸、头颈、衣摆及饰件通道已定义父级和局部量，当前状态为规划试验。

## 实用速度试验

| 视图 | 周期行程／时长 | 186×248 速度 | 实际结果 |
| --- | --- | ---: | --- |
| S04 | 36 px／0.75 s | 8.22 px/s | 原条件稳态一处闭孔。复用原注册 G02 PNG，增加解剖右腿抬高时的显露权重后，三段共 435 个相位通过检查 |
| S05 | 36 px／0.75 s | 8.22 px/s | 三段各 49 个真实相位通过初筛 |
| S05 | 48 px／0.85 s | 9.67 px/s | 三段初筛和 104 帧连续起步、行走、刹停通过，实测原画足锁误差小于 7e−14 px，末态中性 |
| S05 | 60 px／0.88 s | 11.68 px/s | 三段各 49 个真实相位通过初筛 |

S04 扩步试片沿用 G02 的冻结注册、纹理、A128 限制和绘序。它只增加右腿摆动时的显露，中性零差。S05 的 48 px 样片覆盖一个起步段、三个稳态周期和一个刹停段。两种试验均联动周期行程、着地点、世界根和足部支撑。当前零踝角、原行形变和抬脚高度沿用 D16，已有独立膝轴、独立踝角或骨盆横向转移的证据仍不足。下一步以双向候选作为两侧实用速度入口，优先检查 186×248 下的支撑转换和近臂反摆，再扩大接缝专项验收。R04 的 20/24 px 诊断继续保留。表中各项均为试验，未加入正式 profile。

## 工程与复跑

命令在 R05 仓库根执行。使用 Python 3.13 加载 Studio 的 `requirements.txt`、LOCO 的 `requirements.lock` 及 Playwright。浏览器验收需要本机 Chrome，检查脚本还调用本机 Node.js 和 ffmpeg。下列变量使用 R04 本机验收环境，其他机器可替换为已安装的同等环境和冻结输入目录。每次为专项输出指定新目录。

```sh
export R04=${SSD1}/U-AETHERIA-Avatar-Studio-R04
export LOCO=${SSD1}/Qiguang-C03-LOCO-R02-B
export R05=${SSD1}/U-AETHERIA-Avatar-Studio-R05
export R03_CHECKOUT=${SSD1}/.codex/worktrees/avatar-studio-r03/U-AETHERIA-Avatar-Studio
export C03_INPUT=${SSD1}/.codex/worktrees/avatar-studio-r02/U-AETHERIA-Avatar-Studio/private/c03-r02/input
export STUDIO_PY="$R03_CHECKOUT/.venv/bin/python"
export PYTHONPATH=".:$LOCO"
export PYTHONDONTWRITEBYTECODE=1
"$STUDIO_PY" adapters/webgl2/r05_live.py "$R04/assets" "$R05/live-package" --serve
```

实时服务打印 loopback 预览 URL。用速度选择及播放、暂停、继续、停止观察两个实际绘制尺寸。启用正式角色素材的前提是本机冻结输入通过身份校验。

```sh
"$STUDIO_PY" adapters/webgl2/r05_live.py "$R04/assets" "$R05/recheck"
"$STUDIO_PY" adapters/loco/r05_speed_probe.py "$R04/assets" "$R05/speed-recheck"
node adapters/loco/r05-upper-witness.mjs "$R04/final-recheck"
"$STUDIO_PY" adapters/webgl2/r05_soak.py "$R04/assets" "$R05/recheck/package" "$R05/soak-recheck.json"
R03_S04_TRACE="$R03_CHECKOUT/evidence/s04-controls-g02.json" \
  "$STUDIO_PY" scripts/local_checks.py --output-parent "$R05/checks"
"$STUDIO_PY" scripts/c03_mesh.py "$C03_INPUT/recipe.json" "$R05/c03-build-recheck"
"$STUDIO_PY" adapters/webgl2/c03_mesh.py "$R05/c03-build-recheck/build-a/current" "$R05/c03-gpu-recheck"
```

退出码为 0 时检查 `recheck/mask-parity.json` 的 `failures` 和 `alphaValues`，以及 `recheck/leg-chain-quality.json` 的 `neutral`、`topology_peak`、`control` 和 `released`。该目录还包含每帧成本和两个尺寸的实际样片。`recheck/package/mask-recipe.json` 列出参与供体取样的注册图层及固定 Alpha，`chart.json` 给出 PNG 散列和素材图层。R04 的 `final-recheck` 是冻结原生控制复跑目录。需要重建时可按 [R04 复跑命令](r04-acceptance.md) 运行 `r04_controls.py`，再把该输出目录传给上半身复核入口。常驻实测读 `soak-recheck.json` 的 `start`、`end`、`elapsed_s`、`samples` 与 `final.released`。

C03 重建两次比较 89 份文件，81 张冻结纹理和中性 PNG 一致，WebGL2 在 129 个登记姿势回归中检查了中性像素、发梢形变和折叠保护。R03 单任务在途、generation 与 282 帧真实 S04 回放进入 checkout 检查。R02 回退依赖及冻结 D16 profile 使用既有通过证据和当前文件身份校验。

DeepSeek 保持 P0。原七层模型、提示词、参考板和 12 件注册清单继续在原私有目录。H01 继续由独立美术支线冻结及验收，R06 是已有登记输入。本轮新增付费 API、采购、托管计算、外部 Gemini 提交均为零。生产 Renderer 继续由主项目维护，OD-010、OD-011、OD-012、OD-015 保持开放。
