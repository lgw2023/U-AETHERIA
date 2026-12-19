# H2 · 半身分层包与离屏验收

H01 采用第一张半厚涂成年女性立绘，正面、日常装、胸腰以上。身份、风格及服装已选定。源 PNG 为 1086×1448，已有透明度。制作端保留原始采样，扩边后画布为 1536×2048，窗口取 1152×1536 有效视窗。**原画有效分辨率低于 H0 要求**。扩边没有提升细节精度，高分原件仍待补齐。H2 可用于验证真实链路，不标为高分发行资产。原图、表情图、制作工程、私有清单、包、公钥和结果图全部在仓外。

## 复验

在支持 Metal 的 Mac 上使用 Swift、pkg-config 和 libpng 1.6。H0 默认构建继续只用系统工具。以下命令生成程序合成的校准块，运行完整的签名、裁切、读回与异常输入测试。终端最后出现拒绝 link.avatar 属于预期结果。

```sh
D=$(mktemp -d /Volumes/SSD1/h2-test.XXXXXXXX)
bash spikes/avatar-h/verify-signed.sh "$D"
```

真实制作时用新的私有输出目录，把 PROJECT 设为含 stage.json 和 PNG 的目录，把 MASTER 设为透明工作母版。编译时生成一次性本地 P-256 签名密钥，私钥只在内存中使用。核对公钥来源后单独保存 65 字节 X9.63 公钥。此操作仅用于独立沙盒验收。应用发行密钥、主线加载器与 DMG 均不参与。

```sh
umask 077
D=$(mktemp -d /Volumes/SSD1/h2-private.XXXXXXXX)
mkdir "$D/package" "$D/trust"
bash spikes/avatar-h/build.sh "$D" --signed
FILE="$D/package/qiguang-h01.avatar"
PIN="$D/trust/local.x963"
"$D/HPreview" --compile "$PROJECT" --avatar "$FILE" --public-key "$PIN"
"$D/HPreview" --avatar "$FILE" --public-key "$PIN" --test --master "$MASTER" --output "$D/audit"
"$D/HPreview" --avatar "$FILE" --public-key "$PIN" --state idle
```

从已保管的公钥验签。不可直接采用陌生包附带的公钥。签名模式拒绝验证失败的包。首次合成成功后才开窗。窗口走同一套合成器。无参数仍可复验 H0 占位角色。

## 制作工程约定

沿用 [h-stage-v1](h-stage-v1.md) 的容器、签名和坐标。工程示例由 `HPreview --fixture 新目录` 生成。包内 manifest 使用 Codable 排序键、无空白、无斜线转义的 UTF-8 JSON，重复键、未知字段和非规范表示都拒绝。工程索引的 images 为空数组，编译器生成该表。输入是 libpng 输出的非交错 sRGB RGBA8 PNG，文件名为安全标识符加 .png。PNG 仅含 IHDR、可选 sRGB、IDAT、IEND。每个平面使用独立 ID。

- canvas.viewport 和 rect 使用画布绝对像素。可见层按父在前排列，根省略 parent。编译器取 alpha 大于零的最小包围盒并加回原始偏移。加载器再验紧边界。所有平面都参与解码尺寸、Metal 对齐大小和实际 allocatedSize 检查。常驻预算还包含唯一的紧边界 RGBA16Float 线性合成面。一次性测试读回、CPU 解码暂存与系统窗口交换链分开计。
- regions 固定为 eyeL、eyeR、mouth。每区由 layer 标识归属，mask、base、target、detail 四张局部贴片共用该区 rect。眼区分别对应眼裂、补全的巩膜、闭合眼睑、带高光虹膜。travel 为双轴最大偏移。蒙版红通道裁眼裂，绿通道表示眼睑弧度，alpha 限制局部覆盖。嘴区对应唇周与开口遮罩、口底、微张、微笑。表情图只取局部特征。各贴片保留局部坐标对齐，禁止全画幅堆叠。
- guards 的 anchor、cover、fill 和 rect 对应保护锚点、遮挡件、底图及保护范围。逐一移除遮挡件后检查保护区无空洞。中性位按唯一 z 顺序在线性空间做预乘 source-over。读回时反预乘转 sRGB，逐像素比较全部 RGBA 字节，透明像素的 RGB 也须一致。
- limits 每项用千分单位声明下限、零位、上限和每秒速率。H2 只启用 x、y、blink、mouth，使用 H0 时间驱动与包内幅度限幅。速率字段用于后续动态标定。发梢、头颈、身体、眉和挂饰处于中性位。测试输出静息、四向视线、眨眼中间态、闭眼、微张、微笑及拆除遮挡后的局部图。验收包含区域外零变化、无 alpha 漂移、闭眼切换视线不泄漏、减少动态回零。
- 真实表情曲线及遮挡区极限位仍需美术审看。H2 不声明 H3 动态校准、30 分钟常驻、主线对话接入或独立发行已完成。
