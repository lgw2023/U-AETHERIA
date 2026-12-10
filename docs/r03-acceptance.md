# Avatar Studio R03 独立验收

基线为独立 Avatar Studio 仓库的 R02 提交 `b06fc0d6004395cb98b9e92a0b5220f5d486c8ca`。R02 复核 ZIP 经本机重算为 `aa857fbc01249d1c6e224cef1ce0edd2eb9b5905900c0e4ee513a37b2d94b94b`。最终提交和各组实际退出码随复核包的 `verification/summary.json` 提供。C03 原画、源码纹理、S04/S05 冻结工程和完整帧证据存于 SSD1。新增付费 API 调用、采购、外部补绘和托管运行支出均为 0。

## 异步调度

`RealtimePlayer` 限制其拥有的异步求值为一个实际在途任务。刷新繁忙期间不生成新的票据或排队工作。任务完成后，下一次刷新从最新绝对时间采样。仍有效的完整结果可提交，因此求值速度低于刷新速度时仍可绘制。Stop、隐藏、Context Lost 和重启退休 generation 并向生产者发出 AbortSignal。忽略信号的任务占用原槽位直到真正完成。超时报告 `TimeoutError`，退休该任务的结果，并在任务结束后从当前时刻重新采样。普通错误停止当前播放，由显式 Start 恢复。同步采样在同一调用内可绘制，未使用 AbortSignal 时无需分配 AbortController。

虚拟时钟覆盖 10、30、60、120 Hz 与 1、17、95、250、1500 ms 求值延迟的交叉组合。另覆盖长期阻塞、迟到完成、多次退休、Context Lost、隐藏、异常后重启及绝对时间恢复。由于单任务约束，本代不存在两件有效异步任务的完成乱序，仍检查旧任务尝试迟到交付的拒绝。TallFixture 同步测量使用同一编译包、交错运行 R02 和 R03，每轮 30,000 个姿态。R02 原 1800 秒以上 TallFixture 长驻记录保留于原复核包。

## Recipe 与 WebGL2

Recipe v1 增加可选 `parts[].deformation`，其版本当前为 1。它指定规则矩形网格，沿用编译器确定的三角顺序。每个控制以参数名登记稀疏顶点号和源坐标位移。向量在变换前施加，每顶点也可选独立归一化关节权重。运行时检查源偏移和相对于部件仿射目标的最终位移上限。CPU 参考求值与浏览器使用相同的权重和偏移语义。CPU 工坊的静态语义探针仍使用仿射验收，柔性参数由专用 WebGL 相位检查验收。

WebGL2 保留静态 UV、三角索引、部件 Alpha 与既有遮挡绘序。柔性部件使用独立动态位置缓冲。位置改变才提交该部件的顶点上传。用 Float32 坐标检查有向面积、局部退化和网格边界自交。静态部件沿用仿射矩阵。实验已覆盖固定 UV、透明遮罩与后层叠放，单独动态剪裁模板和全身隐藏结构还需按部件开发。

## C03 正式素材

在 E02 正式模型的 Ahoge 上用 6×5 网格做连续弯曲。根部两行钉住，顶部三行按 Recipe 控制量变形。两次完整编译产生 89 件字节一致的输出，81 张冻结纹理及中性 PNG 与 R02 一致。Chrome 在 Apple M4 ANGLE Metal 上检查 129 个相位。中性预乘 RGBA 与原画参考逐像素相同，A128 轮廓相同。变形峰值有 9,614 像素变化，目标区域外为 0。区域内未见新增 A128 闭孔或新增分离组件。退化三角形输入被拒绝。两档样片分别使用 186×248、372×496，每档含浅深底及静态参考。

该 C03 部件的连续求值、纹理配准、缓存和实际绘制均由独立 Studio 实现。C03 眼部、全身遮挡、原有双遍生产 Renderer 仍使用已有专用路径。实测区分 CPU 姿态、顶点上传 CPU 开销、绘制提交、GPU fence 完成观察和同步读回。无头浏览器生成的样片和 GPU 提交均未用于估算真实屏幕呈现次数。

```sh
PYTHONPATH=. .venv/bin/python scripts/c03_mesh.py "$C03_R02_INPUT/recipe.json" private/c03-mesh
PYTHONPATH=. .venv/bin/python adapters/webgl2/c03_mesh.py private/c03-mesh/build-a/current private/c03-visual
```

## S04 与具身输入

R03 候选使用世界锚定的交错起步、稳态和刹停，根行程分别为 4、16、4 px。起步、刹停用积分速度曲线维持段边界速度连续，稳态保持匀速。稳态的两个摆动足依次跨步，起步结束和稳态周期末保持交错姿势。DoubleSupport 描述两足接触，Staggered 和 Neutral 描述局部站姿，Idle 描述已完成停稳。早停和晚停请求均在当前稳态周期完成后走单步刹停，根速度逐渐归零。旧的双向 16 px 和 8 px 选项保持原样。

独立找到且复现了原生像素门禁中的接缝缺口。不同摆脚时序会移走缺口的相位，仍可能留下闭孔。G02 试验使用冻结内衬相邻布料连续向下重叠 2 px，约束在源中性实心范围内，随近脚抬起渐进显露。该小层在检查用适配器运行时插入，冻结文件保持原散列。复核包保留全程密集扫描及控制摘要。三段各 1,272 个密集相位均通过原生像素门禁。原生样片和局部接缝证据留本机。

```sh
export PYTHONPATH="$LOCO_R02_B:$PYTHONPATH"
.venv/bin/python adapters/loco/scan.py evidence/s04-g02-dense.json --lead R --backing --dense
.venv/bin/python adapters/loco/verify_controls.py evidence/s04-controls.json --lead R --backing
.venv/bin/python adapters/loco/video.py private/s04-video --lead R --backing
.venv/bin/python adapters/loco/preview.py --width 372
R03_S04_TRACE=evidence/s04-controls.json node --test tests/*.test.mjs
```

`motion_binding` 在 Recipe 中声明视角和解剖左、右足的独立局部 X/Y 参数。S04 控制回放将 LOCO 真实包输入 `evaluateMotion`，验证世界根偏移、支撑与摆动、解剖侧、绝对时间、generation 及旧结果退休。接口对未绑定视角返回 `unsupported`，对过期时刻或 generation 返回 `stale`。LOCO 负责规划、脚锁、落点和支撑锚。原生 24 层仍使用 LOCO 栅格路径。通用姿态接口验证用原创双足图形，当前未迁移正式 S04 服装与遮挡图层。

S05 复现两个旧接缝，缺口分别为 3 px 和 2 px。已有冻结补绘全开不足以填补这两处。沿远左 G03 真实隐藏补绘重配准的试片分别补齐 3 px 和 2 px，也在缺口之外改变了 63 和 70 像素。它只通过两个失败姿态的诊断，仍需连续相位、近右腿后缘和后衣摆组合的整段复核。保留现有合格 profile，当前无需向 Gemini 请求替代该试片。

## DeepSeek 权利

主仓审计和逐件 JSON 复核了 24 件 DeepSeek 记录。R02 板内四件和两件高清来源的 SHA-256、精确来源路径与逐件权利档匹配。补取 7 件上游记录，6 件与审计散列一致。Atlas 的可变分支记录已更新，现行三视图页仍将 DeepSeek 三视图标为派生展示并保留上游许可声明。冻结的 2400×1870 总板、提示词及 12 件注册清单保留于本机。[Atlas 三视图](https://selinlee.github.io/ai-moe-atlas/zh/chibi/)

| R02 参考 | 外部服务核定 |
| --- | --- |
| 原白底立绘 | 最接近独立参考的单件。上善无形原型与 ZipZipPipe 二创的非商用同方式共享声明已有上游记录。精确原作和品牌元素的权利链未闭合 |
| 八表情板 | lmy414 的非商用生成补全许可仅覆盖其适用贡献，原角色及外部提交权限仍待确认 |
| 待机、侧面并腿、背面并腿三件动作裁切 | JAdpp 动作许可覆盖其适用贡献，分别核对原图集和派生链，原角色和品牌范围未闭合 |
| 派生 Q 版三视图 | Atlas 的展示派生范围未提供本用途所需的授权，保留固定来源的原角色许可声明 |

六项中可确认直接用于 Gemini 网页版的集合为空。Gemini 将附件作为用户提交的数据处理，现有 CC 条件与版权链需针对这一用途逐件确认。正式素材没有上传，真实回件与新增冻结图层均为 0。[CC BY-NC-SA 4.0 法律文本](https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode) · [Gemini Apps 隐私中心](https://support.google.com/gemini/answer/13594961)
