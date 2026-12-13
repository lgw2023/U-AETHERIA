# Studio · 连续口部形变 R01

本模块用于独立 WebGL2 研究画布。一个场景表示一条已配准的连续路径。形状由控制点给出，时间、音频和表情调度由调用方管理。固定眼口模块、C03 和生产入口的调用方式保持原样。

## 最小例子

从同源页面加载模块及相邻的 local/area.frag。需要支持 EXT_color_buffer_float 的独占 WebGL2 画布。

```js
import {SpeechPass, shaders} from './adapters/webgl2/speech/pass.mjs';
import {diamond} from './adapters/webgl2/speech/diamond.mjs';
const pass = new SpeechPass(canvas, diamond(), await shaders());
pass.draw(0.5, 12);
const hd = pass.read(), work = pass.read(-1);
pass.dispose();
```

连续预览在 requestAnimationFrame 中调用 draw(t, frame)。t 为有限实数，闭区间 [0,1]，每帧绝对求值，支持任意反向。frame 用于错误定位。上下文丢失时停止调度，显示外部中性底图，调用 dispose()。收到 webglcontextrestored 后用原绑定重建并从零开始。销毁幂等。read 仅用于测试，正常播放无需回读。

## 场景

所有格点中心为整数，原点在局部左上，向右向下为正。源和目标共用单位及裁区。全幅部署方按整数原点贴回，工作原点须按 num/den 精确对齐。建议小裁区，索引规模取决于运动范围及三角形数。

| 字段 | 契约 |
|---|---|
| w、h | 高清裁区宽高，各为 1 至 4096 的整数 |
| num、den | 工作图比例，正整数，1/2 至 1，den 至多 16，缩后宽高为整数 |
| base、work | 冻结高清和工作底图，行优先直通 RGBA8 Uint8Array。活动区不透明，混合工作足迹预乘积分后须与初值一致 |
| mask、oral、teeth、seam | 每项 w×h 个 Uint8，取 0 或 1。分别标记可写区、固定显露有效样本、牙带、加速退出的中性闭线 |
| rest、speech | 两端独占部件按归属放入的局部材料图集，直通 RGBA8，Alpha 255 表示有源。图集须由绑定方核验来源及归属。混色样本沿真实轮廓分摊，固定侧与运动侧共享样本 |
| curves | 最多七个材料带，每带 linear、smooth 或 opening，恰一带 opening。第八槽保留给环外同址过渡 |
| rows | 端点折线及拓扑的三角表，每行先给带号，随后三组 [x0,y0,x1,y1] 展平。公共节点完整四元组必须相等。外缘、内缘、亮带和邻肤共用对应节点。开口中性退化，其余有向面积恒正 |
| anchors、minArea | 固定外环节点 [x,y] 数组及正的材料面积下限，单位 px²。绑定方用分带节点间距表达局部厚度。面积下限约束各三角形，不代替美术厚度判定 |
| turnover | 闭线权重归零的参数，范围 (0,1] |
| neighbors | 每个跨界牙带源配一对 [源编号,已核准替代编号]。编号为 y*w+x。替代源须有运动侧面积且非牙色。无此类源时用空数组 |

## 流程与诊断

geometry.mjs 将完全相同的端点对合为一个顶点，检查固定简单外环、内边反向配对和有向面积二次函数的全区间最小值。将运动材料按两端单位格公共细分。16 个参数区间仅用于加速查找可能相交的多边形，区间内无位置量化。每帧 CPU 先对开口做双精度积分并预检实际缺源，上传一张 R32F 覆盖纹理。GPU 按 t 移动多边形，逐边积分与单位格的交面积。开口面积距 0 或 1 小于 1e−5 时使用同几何双精度预检值抑制消减误差。口内按目标格固定取样。跨牙带外片仅同格显露时按当前覆盖与终点覆盖之比取色，其余份额移交显式邻点。混色面积只计一次。

运动片的双源比例由对应带的 t 或 t²(3−2t) 指定，闭线用 min(t/turnover,1) 的平滑值。颜色按互斥面积加权，消除浮点权重和的舍入残差并取最近偶数。工作图复用固定模块的有理数面积着色器。全程不读取目标帧。

- pass.plan.mesh 给出顶点、面、公共边号、外环和面积极值。positions(t) 返回当前几何。trace(t, emit) 用双精度记录目标、原源、供体、带号、面积、供体比例。它只用于追查，不参与着色。
- read(1)、read(2) 为两组 RGBA32F，依次表示八个互斥面积。read(3) 为中性总贡献、供体总贡献、剩余闭线、跨界牙带外侧贡献，后两项是子集。read(0) 与 read(-1) 返回局部高清及工作 RGBA8。
- 非法场景及参数抛错。缺源在写入前抛出 error.missing，逐项包含 frame、t、layer、target、source、kernel、area、reason。坐标为局部整数中心，材料层为带号。源格核为二维单位格面积，原供体预配准滤波由绑定方另记。曲线、核、有效位或活动路径改变后须重新验证源足迹。
- 使用 node --test tests/speech.test.mjs 检查几何与负例。macOS 安装 Studio 依赖和 Chrome 后，python3 -m adapters.webgl2.speech.probe 执行独立菱形逐格对照，拒绝软件设备。真实场景输入及其验收脚本只保留在本机。
