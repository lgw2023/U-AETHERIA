# Avatar Studio Recipe v1

- [机器可读 JSON Schema](../schema/recipe-v1.json)
- [宽体示例](../fixtures/wide/recipe.json) · [高身示例](../fixtures/tall/recipe.json)
- 继承 ADR-0005 的认知身份与外观分离、ADR-0018 的资源包与衣装绑定、ADR-0026 的软件与资产授权边界。表现选择、优先级、Stop 和回执归属 Avatar Presentation Coordinator。

## 生产数据

| 字段 | 含义 |
|---|---|
| `character_id`, `body_form_id`, `outfit_id` | 稳定角色身份、独立身体形态和衣装 |
| `schema_version`, `package_id`, `package_version` | Schema 版本、包标识和三段式发布版本 |
| `canvas` | 画布像素尺寸，左上原点，x 向右、y 向下，解剖左右以角色为准，straight RGBA8 |
| `sources` | 物理文件、作者、来源链、许可、分发范围和外层 SHA-256。ZIP 成员另有 SHA-256。PSD 记录唯一像素层名、原画偏移和可选解码 RGBA SHA-256。PNG 裁片使用原画偏移 |
| `anchors`, `joints` | 带证据状态的画布像素枢轴、单根有向树。锚点可以位于裁片外。头动探针必须实际驱动以 `neckPivot` 为轴的关节 |
| `parts` | 部件语义、解剖侧、父级、全序 z、稳定裁片身份、独占所有权及遮挡声明。显式裁框是半开区间 `[x,y,right,bottom)`。缺省时以非零 Alpha 边界与素材偏移自动配准 |
| `weights`, `mesh` | 每片各关节权重之和为 1。省略网格密度时由裁框决定，生成规则三角网格。R01 每个部件网格共用该权重向量 |
| `reference`, `transparent_rgb` | 注册到整画布的独立原画和可选 zlib sidecar。sidecar 按行优先顺序记录重建画布 Alpha=0 的 RGB，严格匹配输出长度和流终点。没有 sidecar 时，从已验证的参考图恢复透明 RGB |
| `parameters`, `actions`, `physics` | 语义值域含 0。每个参数给定目标、通道与有符号增益。动作探针是范围内非中性样本。物理记录驱动、输出、频率和阻尼，R01 求值固定 125 ms 步响应 |
| `declared_capabilities`, `renderer_mappings`, `embodied_states` | 能力意图、指定适配版本和语义参数的目标通道、具身状态词汇。适配映射发布为元数据，Renderer 需独立验证 |

## 从所有权到画面

1. 先检查类型、Schema、引用、权重、有限数值、解剖侧和排序。再查资产摘要、ZIP 成员、PSD 图层和裁片注册。
2. 从前往后分配原画可见像素。 `exclusive` 输入自带已确认独占裁片，重叠导致失败。 `allocate` 使用候选遮挡掩码领取仍空闲的原画像素，并从已验原画拷入对应直通 RGBA。 `hidden` 零中性可见度，需有可追溯且已确认的底稿。 `occluded_by` 校验绘制合同，R01 的图像可见性由 z 和实际材质 Alpha 决定。
3. 用独占裁片重建中性 RGBA，并与独立参考逐像素比对。失败阻止发布。 `ownership.png` 用 16 位像素记录所有者，一阶起算按几何文件部件全序，0 表示无人拥有。
4. 求值时沿父子树乘各关节仿射矩阵，从枢轴和 Recipe 参数范围得出旋转、平移、缩放，再按部件权重求和。局部动作叠加在该部件上。CPU 预览用同一变换逆采样实际材质。R01 网格采用每片统一权重，后续可通过新 Schema 扩展到逐点权重与非仿射变形。
5. 能力表由实际栅格像素和受影响语义部件生成。注视和眨眼都需覆盖解剖双侧，物理探针需与无弹簧的结果产生区别。表情和口型为样例能力，未通过音频对齐的实时口型也需另验。具身运动在正式 Host 回执前保持未验证。
6. 用规范化 JSON、固定编码依赖和相对文件哈希编译资源包。以 manifest SHA-256 为版本目录名，写入、同步、逐件核验后切换 `current` 符号链接。发布锁保护同包并发，切换前中断保留旧版本。内容摘要用于独立复验，跨平台字节一致依赖固定 PNG 编码环境。

## 证据与适配范围

`inferred` 表示几何或文件名生成的候选，`confirmed` 表示已审查的坐标或来源，`frozen` 表示有既有确认和摘要的输入，`unknown` 保留信息缺口。按 Alpha 得到的可见掩码和候选遮挡处应分别保留。未知底稿保持缺件状态。

通用求值可在浏览器工坊通过已编译姿态预览。Cubism 映射仍是候选。C03 LangCore 适配按固定版本验证纹理、注册、绘序、网格和 rig 哈希，复用前序 AGPL 的 C03 物理和专属角色形变。通用权重和父级有实际 CPU 求值效果。把任意 Recipe 的骨骼和网格绑定导入 LangCore 或 Cubism 需要各自的动态适配器。未来具身接口使用 DoubleSupport、Staggered、Neutral、Idle 四种不同状态。
