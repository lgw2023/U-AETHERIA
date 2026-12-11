# Avatar Studio R10 · S05 关节链与接触试验

## 输入和可信程度

R10 继承 R09 冻结提交 `23dc12babc6899a86a29ca2f5713e3201e3a52c4`、复核 ZIP SHA-256 `5a31b135aabe9aa66bf5f631a88ddd96bdfcbe68a5293f4bf325365edbec9b10` 及正式组合 `QIGUANG-C03-R09-FULL-BODY-D36`。D48 候选由 R06 的 Candidate 读取 [S05 D48 数据](../adapters/loco/profiles/s05-d48.json)，采用 R05 的 48 px 和 0.85 s。起步、稳态和刹停都使用同一绝对时间 LOCO。

[关节链 v1](../adapters/loco/profiles/s05-r10-joints.json) 记录两条解剖腿、每条链的父子关系、各枢轴、接触底行、半开区间、适用图层及每项的来源。测得像素采用现有接触契约。右靴底行为 y=1322，半开段为 [600, 651)。左脚远侧可见碎片的底行与完整注册靴不同，完整注册接触采用 y=1313、[636, 655)。两只脚在世界中共享地面高度。骨盆、髋、膝、踝来自已有美术推定。两段投影长度、弯折方向、权重和范围属实验参数，尚无独立骨骼标定。C01 原 41 相位/侧、±10° 局部扫描作为单变量证据使用。

- 可见层按正式绘序保留。右腿上的腿带和扣与右髋附近补绘随右腿变形。远左腿继续使用 G03 皮肤增量与 G03 靴体、靴口和接缝供体。
- 靴管延伸随 shaft，内壁随 cuff，胫末与皮肤随 leg。关节实验复用现有 G04 髋、衣摆内衬及 G05 靴管、内壁、胫末的纹理。后摆与袖下使用既有 R08 供体。
- ankle-only 使用既有行网格、刚体平移和 PoseEvaluator 父子节点。鞋体和靴管延伸在推定踝点转动。IK 试验增加 pelvis → hip → knee → ankle，使用登记行过渡带的 smoothstep 权重。脚面姿态由独立 ankle 节点消去小腿相对旋转。
- 坐标从原画整数像素中心进入 GPU 边坐标时加 0.5。显示位置为局部点加 LOCO 世界根在舞台上的投影。接触误差换算采用契约的 1241 px/角色身高及 movement anchor。舞台纵向保留登记靴的高度偏置。
- 通用求值器使用点、长度、范围和权重。角色名与图层名只出现在角色资源配置与 R10 专项见证中。

## 接触与求值

接触状态为 HeelContact、FlatSupport、ToeContact 和 Swing。指定材质点 p、其舞台锚定点 a、舞台根偏移 r 和角度 θ 时，任一材质点 q 的局部目标为 `a − r + R(θ)(q − p)`。加回根后，该材质点停留在 a。FlatSupport 使用零角度。接触交接在相同的零角位姿发生，各接触点保持各自的舞台位置。原创非矩形靴夹具覆盖 0～4° 的固定点交接、根变化、摆动离地及无穿透。

真实靴体先测试旋转摆动。用冻结靴体 A128 的每列底点作为离地包络，另用 GPU 单独绘制鞋体图层读取阈值底行。接近落地时，正的亚像素余量会落在与地面相同的栅格行。Heel/Toe 固定支点从接触区间两端取样并对完整已登记包络做穿透检查。真实滚动通过需要找到可连续交接的实际接触点，并验证其世界误差和可见边界。原有中点继续服务于零角度 FlatSupport。

独立二维 IK 使用解析三角解，报告不可达、超范围以及有效解。LOCO 提供踝目标和原有支持状态，实验算法只求局部骨盆、髋、膝、踝。骨盆使用小幅局部位移，腿长使用可追溯的推定投影作为试验种子。接近伸直极限时，在髋行程约束内补偿目标，支撑鞋底继续按世界锚点独立核对。骨盆的位置属于姿态近似，质量分布与动力学仍需单独验证。

## 遮罩验收和回退

旧规则继续处理零关节参数的行网格。实验路径把刚体或三角网格的目标与供体逆映射到本地纹理，按与 GPU 相同的坐标约定生成裁切数据。显露强度使用部件相对位移，接缝保护段随旋转后的目标映回源行。仍使用已有的 A128、羽化和 G03 规则。逐帧对照 R09 同一 LOCO 相位，将靴底误差、接缝闭孔、固定区域变化、可见增量和资源清理分别取证。规划层、像素层和视觉评审各自有独立通过范围。双向正式 D36 及 R06、R04、R02 与 R08 独立入口继续可复跑。

## 本机复跑

沿用 [R05 环境](r05-acceptance.md)，提供冻结 S05 注册目录 `S05_REGISTRATION`、R09 的 S04 注册目录 `S04_REGISTRATION` 以及 SSD1 上的新证据目录 `R10`。先建空的 `native-d48` 子目录。真实运行需要完整私有包，脱敏 ZIP 包含结果摘要和散列。

```sh
"$STUDIO_PY" adapters/loco/r04_dense.py "$R04/assets" "$R10/native-d48" --gait d48 --workers 3
"$STUDIO_PY" adapters/webgl2/r10_d48.py "$R04/assets" "$S05_REGISTRATION" "$R10/full-body"
"$STUDIO_PY" adapters/webgl2/r10_joints.py "$R04/assets" "$S05_REGISTRATION" "$R10/joints"
"$STUDIO_PY" adapters/webgl2/r10_diagnostics.py "$R04/assets" "$S04_REGISTRATION" "$S05_REGISTRATION" "$R10/diagnostics.json"
"$STUDIO_PY" adapters/webgl2/r09_full_body_check.py "$R04/assets" "$S04_REGISTRATION" "$S05_REGISTRATION" "$R10/r09-control"
"$STUDIO_PY" scripts/local_checks.py --output-parent "$R10/checks"
```

长间隔证据在 R09 工作坊 URL 加 `?diagnostics` 打开。以 50 ms 为记录阈值，捕获浏览器单调钟、相邻提交、generation、运动阶段、计划请求在途与完成耗时、rAF 等待、加载、视角切换、可见性、求值、遮罩、上传和提交。方向请求以浏览器请求编号与服务端 accepted、replaced、retired、completed 或 current-direction 联结。浏览器绘制提交可与本机 GPU 回读核对。物理屏幕呈现和 R09 历史最长间隔的根因未由此次短测追溯。
