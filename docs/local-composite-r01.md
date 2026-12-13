# STUDIO-LOCAL-COMPOSITE-R01

从 Avatar Studio R21 dc4aed80279d2ba773c8774e560d9d84bb7ea24d 分出的独立 WebGL2 试验。保持生产入口及 Recipe v1 不变。只处理配准到同一局部坐标系的表面颜色，轮廓 Alpha 继承原表面。未接入转身、全身运动或桌宠。

## 复用边界

- studio/capability.py 的 blink、gaze 做动作检查。web/mask-recipe.mjs 的 MaskEvaluator 可计算显露、位移采样及覆盖遮罩。它们不保留混合工作像素中各原画样点的颜色和几何。
- adapters/webgl2/r21.frag 的 paint、inkAt、curveUV 和 PATCH 已支持预乘、连续采样、局部投影及转身时的远眼遮挡。r21.mjs 的绑定以已登记的面、视角和姿态为输入，缺少两眼独立列曲线、眼球位移及最终的局部面积重建。R22 在检查时亦使用 R21 Studio。
- 这里单独验证按眼独立控制的局部材质替换。HD 阶段先按归属取真实源色，对移位的预乘颜色、覆盖和标记取同样的四个邻点，再用眼裂和睫线透射率遮挡。上睫线与闭合线分别按列反查 Y，固定梢保留。闭合末段在最后 15% 用 smoothstep 收尾。校色权重按工作位移绝对值较大轴从 0 到 1 平滑启用。固定贡献来自同一高清足迹，保留到面积降采样完成。遵循现有 8 位编码色域和母版合成后量化规则。
- 工作画布使用真实编译件组装的局部 RGBA。任何接触授权源样点的工作像素都从完整足迹计算，包括未授权邻点的原始贡献。其余工作像素不写入。中性走相同路径。无需全身 HD 或姿态位图。

## 接口

以 adapters/webgl2/local 为相对路径提供模块和同源着色器。使用专用 canvas，WebGL2、EXT_color_buffer_float，左上原点，直通 RGBA 字节。模块持有 GL 状态。绑定验证通过后上传一次。调用者保持画布尺寸，逐帧只传每个区域的闭合度和以高清像素计的向右、向下位移。

```js
import {LocalComposite, shaders} from './composite.mjs';
const pass = new LocalComposite(canvas, binding, await shaders());
pass.draw([[0.5, 0, 0], [0, 0, 0]]); // 顺序与 tiles 一致
// 销毁、取消或重建时
pass.dispose();
```

binding 含 width、height、work (Uint8Array)、tiles。工作窗口上限 4096×4096 且至多 4194304 像素。每个 tile 字段如下。

|字段|要求|
|---|---|
|w, h|高清矩形，含运动和面积足迹。单边 ≤1024，最多 8 块，合计 ≤524288 像素。|
|x, y|工作窗口内的整数左上角。不同块工作矩形不得重叠。源、工作原点在同一缩放网格边界，采样位置为像素中心。|
|num, den|工作与高清比例。1/2 至 1，分母 ≤16，w、h 为分母的倍数。使用精确矩形交叠，最多 3×3，整数累加预乘贡献，除法取最近偶数。|
|dx, dy|非负整数位移上限，帧值可为小数。均为 0 时不加载运动素材，4–7 平面留零。每个眼裂点若无眼白底，整个反查包络必须都由移动盘覆盖。|
|columns|Float32Array，每列依次为开眼顶、底、闭合中心、上缘总位移。Y 为块内行号，允许浮点。|
|trace|Float32Array，每高清点固定睫梢权重 0–1。|
|planes|Uint8Array，10 个连续平面，每面为 w×h×4，行优先。|

平面 0 为可见部件按所有权重建的局部源，1 为闭合睑肤，2 为闭合睫线，3 的 RGBA 分别为授权区、真实眼裂、原上睫、原下睫的二值归属。4/5 为移动虹膜盘原色和校色，含瞳孔、高光及续面。6/7 为眼白原色和校色，含可暴露补底。校色沿用原归属，未修正处拷贝原色。8 的 RG 为瞳孔、高光标记。9 为眼裂外衔接底。4、6 的覆盖及标记按源所有权提供 0 或 255，禁止将抗锯齿输出反推为二值。睑肤、睫线和衔接底均接受分数 Alpha。所有眼裂点须有完整睑肤。供体和工作画布一致性须由导入方独立做中性回读检验。

非法输入抛错，双眼姿态先共同检查再提交。调用者保留原渲染路径，遇到初始化失败、上下文丢失或尺寸变化时停用此画布并销毁实例，恢复后用新画布重建。禁止复用旧实例。这里没有切换正式产品的后端。

## 复跑

在仓库根和 R21 的 Python / Playwright、Chrome Metal 环境执行。

```sh
node --test tests/local-composite.test.mjs
python3 -m adapters.webgl2.local.fixture "$OUT/synthetic"
python3 scripts/local_checks.py --output-parent "$OUT/checks"
```

fixture.py 包含跨比例、半透明与非矩形眼裂夹具，参考使用独立整数微网格。probe.run(out, work, tiles, poses, frames) 只拦截本次页面的本地请求，读取默认帧缓冲和 HD 附件。诊断浮点通道依次为实际眼裂权重、未覆盖权重、瞳孔和高光贡献。frames 大于零时另跑 requestAnimationFrame，测提交墙钟、进程 CPU 时间、GPU 查询、JS 堆及进程 RSS。计时段不读图。逻辑分配不含默认画布和驱动内部开销。每次复建校验首帧及资源释放，另测丢失上下文。短测不代表常驻、屏幕呈现或整机功耗验收。私有适配、帧和逐位置对照只在本机保存。
