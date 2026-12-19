# avatar-stage-v2 · Metal 运行包契约草案

本稿定义单套外观的离线编译产物。适用 [ADR-0018](../decisions/0018-avatar-assets-and-packaging.md)、[H01 半身规格](../art-direction/qiguang-h-series-spec.md) 和 [R-P7](avatar-rp7.md)。格式待实现。角色 ID、记忆、会话和授权留在 Core。包内只容纳声明式数据和纹理，无脚本、网络地址加载、文件系统引用、着色器源码或对话数据。

## 二进制边界

沿用 [stage_pack.py](../../spikes/avatar-studio/adapters/metal/stage_pack.py) 的 80 字节布局。建议新 magic 为 ASCII `AVSTAGE2`，接 8 字节无符号小端索引长度、64 字节小写十六进制 SHA-256（原始索引字节）、UTF-8 JSON manifest、PNG 数据区。数据区首字节固定为零，偏移从数据区开始算，第一张图偏移 1。导出按资源 ID 排序，键排序、无多余空白、禁非有限数；相同输入与工具版本产出相同包字节。独立 .sig 不参与可重复字节比较。

包上限 96 MiB，索引 2 MiB，图像至多 512 张，每张压缩不超过 8 MiB，解码不超过 2,097,152 像素。纹理池沿用 24 MiB，先按设备对齐估算最坏同帧集合，再以实际 allocatedSize 复核，当前帧禁止驱逐。超限先裁片、降采样或减少常驻层，不能由 manifest 上调。合成面、临时解码区、drawable 和峰值 RSS 单列。母版仅作离线输入。

### 清单字段与单位

以下为 v2.0 首批字段。标识符区分大小写，限定 ASCII 字母、数字、点、横线和下划线，长度 1–64。拒绝重复 JSON 键、错误类型、非整数的索引、布尔冒充数字及未知的必需能力。坐标原点为画布左上，x 向右、y 向下，几何以工作画布像素计，矩形为半开 [x,y,w,h]，左眼指角色自身左眼。画布至窗口等比适配，AppKit 坐标只翻转一次，命中用同一逆变换。

| 字段 | 内容与检查 |
|---|---|
| adapter / version / minor | 固定 avatar-stage-v2 / 2 / 0，须匹配 magic。仅 extensions 下可加可忽略字段。未知主版本拒载 |
| package_id / package_version / compatibility | 稳定资源 ID、语义版本、最低读取器版本。分发清单按包摘要绑定 ADR-0018 作者、来源、许可、渠道与逐项文件证据，包内自述不能授权 |
| canvas | width、height 为 1–4096 整数，anchor 为根锚点，viewport 为画布内可见矩形，cropEdges 指允许穿出的边。H01 仅 bottom。合成面按实际视窗和设备上限分配 |
| images | 沿用 ID → [offset, length, sha256, width, height]。顺序连续且无重叠、尾随数据或溢出。先验长度、PNG 头和像素预算，再验摘要和实际解码尺寸。输入 sRGB RGBA8，上传预乘 BGRA8 |
| layers | 1–128 个部件。每项含 id、parent（根为 null）、image、rect、pivot、z、opacity、可选 mask 与 mesh。裁片尺寸与 rect 一致，pivot 为中性画布绝对点。唯一根、无环，父变换先于子变换，z 唯一且从小到大合成。蒙版引用独立图像及画布矩形 |
| meshes | 每网格含画布顶点、归一化 UV、三角形索引。中性非退化、索引有效、UV 在 0–1 内。先限制总顶点和索引数量再分配，首版建议全包 8192 顶点与 49152 索引。无网格用裁片四边形 |
| regions | 每项由 id、kind、owner、rect 和可选 mask 定义。eyes.left、eyes.right 和 mouth 分别描述眼裂、虹膜运动边界及口腔开口。局部纹理和裁剪随 owner 运动，独立支持不等宽双眼。无眼口能力的静态包可省略对应区 |
| guards | 每项登记区域、跟随层、遮挡层集合、须保护的底层及容许位移。接缝另存配对三角形和重心坐标。固定覆盖、可变开口和允许裁切边独立。每个引用均须存在 |
| parameters / bindings | 参数声明 id、min、rest、max、单位、每秒速率与回中毫秒。rest 必须在安全区间内。绑定声明参数、目标层、通道及按输入严格递增的控制点，线性插值。通道白名单为平移 px、旋转 deg、透明度、网格顶点位移和局部裁剪。中性回到原构图 |
| capabilities / presets | 通用能力映射到必需参数、区域和部件。必需引用缺失则整包失败。未声明的可选能力不显示入口。预设只给目标参数，禁整图时间序列。neutral 必需，由中性层栈复合 |
| safety | 包含 calibrationDigest、各轴实测区间、联合约束、覆盖检查与回退姿态。允许区间为引擎上限、作者域和校准域的交集。交集不含中性、保护区为空或联合约束不可求均拒载 |

示例只展示 H01 的几何与参数片段，实际矩形和幅度须等原件标定。引擎不得写死示例值。

```json
{
  "adapter": "avatar-stage-v2", "version": 2, "minor": 0,
  "canvas": {"width": 900, "height": 1200, "anchor": [450,1160],
             "viewport": [0,0,900,1200], "cropEdges": ["bottom"]},
  "regions": [
    {"id":"eyes.left","kind":"aperture","owner":"face","rect":[488,306,106,55]},
    {"id":"eyes.right","kind":"aperture","owner":"face","rect":[307,308,102,53]},
    {"id":"mouth","kind":"aperture","owner":"face","rect":[395,433,110,52]}
  ],
  "parameters": [
    {"id":"gazeX","min":-1,"rest":0,"max":1,"unit":"normalized","rate":4,"returnMs":240}
  ],
  "bindings": [
    {"parameter":"gazeX","layer":"irisL","channel":"translateX","points":[[-1,-4],[0,0],[1,3]]}
  ]
}
```

H01 要求 breath、blink、gazeXY、expression 和 speech 全部可用。每帧先混合情绪与呼吸，叠加眼口局部控制，闭眼裁剪优先于注视。对同一通道只允许一个最终写入者。按时间限速后将超出联合域的向量沿中性方向收窄至最近已验区间，再求几何与遮挡。异常帧不提交、不出回执，回到已核验中性；中性也失败则隐藏形象并保留聊天。

## 最小改造顺序

1. **锁旧行为。** 固定 C03 v1 包、StageTests 输出、纹理峰值、交互与失败样本。保留 AVATAR-STUDIO/1 作为开发工具输入。把旧包制作及专用依赖移入独立 v1 入口，原 CLI 保持兼容。新 stage_pack.py 路径只读显式工程清单和已登记裁片，复用 Archive 的偏移、摘要和写入逻辑。禁止扫描同目录素材。
2. **共用读取器。** [StagePool.hpp](../../spikes/avatar-studio/adapters/metal/StagePool.hpp) 保留索引边界、摘要、解码、缓存与逐帧预算，validate 原样隔离为 v1 校验。v2 解析出只读 StageDescriptor，严查图、引用和资源预算。已识别但损坏的包不得落入旧格式解析。发布路径把非法输入转换为可恢复错误。
3. **保持信任边界。** [Welcome.h](../../spikes/avatar/native/Welcome.h) 与读取器共用格式识别。固定 App 内 Avatar.p256 公钥和 P-256/SHA-256 整包分离签名，签名上限 128 字节。只接受限长普通文件，在同一快照验证并传递文件描述符。禁止验签后重新按路径读入。开发版保留显式旧包；公开版仅在 H01 审核通过后内置同字节的 Resources/qiguang-h01.avatar 和 .sig，首次启动不扫描旧 profile 的 stage.avatar。更新仅接受明确选中的已准入包，验签和首帧通过后原子切换。
4. **隔离绘制。** [Model.hpp](../../spikes/avatar-studio/adapters/metal/Model.hpp) 的 576×768 合成面、expectedMask=7 与原图 1086×1448、纹理 543×724 是不同空间。Renderer 与 Window 按描述符分派。v1 保留 StageDraw、StageOptics、StageMotion 和旧着色路径。v2 单独使用通用层栈、局部网格、可变区域和保护掩码，复用 Metal 命令提交、时钟、可见性与回执。Audit.metal 对半身只检查声明的必需覆盖区和允许裁切边，保留空白、非预乘、错误边缘检查。Window 的自动踱步、衣装和持书快捷键须按能力关闭。
5. **发行准入。** [release.py](../../spikes/avatar/native/release.py) 现有 .avatar 禁令保留至公开资产清单通过。之后只为精确路径、摘要、签名与分发记录一致的 H01 开例外，拒绝额外素材和私钥。角色签名、应用签名与公证各自验证。首次启动无可信包或无 Metal 仍可聊天，发行候选缺默认包则构建失败。

## 测试矩阵

- v1 冻结回归。v2 用横幅静态、竖幅双眼异宽和极小多层合成夹具，打乱层名与排列，证明与 C03/H01 名称无关。Python 和 Objective-C++ 对正反样本给出相同结果。
- 拒绝截断、错摘要、签名替换、错误版本、重复键、重叠数据、循环父子、孤立蒙版、无效网格、越界矩形、超额同帧分配及未知必需能力。失败时旧包或聊天仍可用。
- 对 H01 做中性复合、Lab32–34、1×/2×、指针命中、窗口隐藏恢复、迟到回执和取消测试。仅对画布底边允许腰部裁切。没有实图前只能确认格式与合成夹具。
