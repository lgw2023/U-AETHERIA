# Avatar Studio R21 · 独立工程候选

继承 b8752156f64d43f23de2a3ead5e4cfc17f4517e5。生产入口仍为 QIGUANG-C03-R09-FULL-BODY-D36。R19-A 继续提供参考画质。历史冻结、H01、DeepSeek P0 和开放事项保持原状。

## 复跑

沿用 [R20 的本机环境及七项资产参数](r20-studio.md)。私有配对另需 Python zstandard。为每轮选择新的 OUT。浏览器使用本机 Chrome 的 WebGL2 和 Metal。以下命令按 Bash 数组展开。

```bash
python3 -m adapters.webgl2.r21_fixture "$OUT/triangles.json"
python3 -m adapters.webgl2.r21_check "${assets[@]}" "$OUT/gpu" gpu "$R19FULL"
python3 -m adapters.webgl2.r21_check "${assets[@]}" "$OUT/0" 0/1 "$R19FULL"
python3 -m adapters.webgl2.r21_check "${assets[@]}" "$OUT/fields" fields "$R19FULL"
python3 -m adapters.webgl2.r21_check "${assets[@]}" "$OUT/sweep" sweep "$R19FULL"
python3 -m adapters.webgl2.r21_live "${assets[@]:0:6}" "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN" --port 8903
# 另一终端
python3 -m adapters.webgl2.r21_perf http://127.0.0.1:8903/ "$OUT/performance"
python3 scripts/local_checks.py --output-parent "$OUT/checkout"
```

普通配对使用单附件图层和完整合成。CPU 可按 R20 方法分片。每对 .zst 是 R20 布局的单附件原始数据，另存 .delta.zst 为从左上开始的 728×564×4 小端 float32 GPU 减 CPU。每个解预乘字节差点另记入 .bytes.npz。fields 单独用四附件重画，编号从 0 起，顺序同 FOCUS。sweep 以千分之一度记录角度。验收须另核对历史参考、冻结键、拓扑、可见贡献和异常记录。

## 栅格和精度

studio.surface/20.1 的 binding 增加 studio.projection/21.1，引用共享的视角、曲线、网格、接缝、地标与局部面信息。基础投影按舞台尺寸变换像素中心。主机以双精度求三角形水平交段，沿用参考的重心下限和语义顺序。共享端点及整行共边由先到的三角形持有。顶点包围框按整数边界提交，片元先查行区间，再用未吸附的仿射系数重建 UV。适用于无折叠的相邻三角网。宽度需小于 2048，最多 1024 个三角形和 65536 个行区间。纵向截面和少数局部曲线仍针对当前供体，未验收任意角色或任意相交透明面。

颜色仅在逐值可逆时存为直通 RGBA8，按字节乘积查表恢复浮点预乘色。裁片重定位只在实际取 texel 时发生。轮廓距离、归属、残差与坐标场保持原精度。按原通道探测 remap 相位，1/32 相位使用最近偶数。面部截面在对角线附近分离 1/4096 的粗项与余数，两项相加后再取样。原轮廓与 A128 判据不变。依赖当前 OpenCV 和 Metal 的乘加及舍入行为，换设备须重验。

D36 保留原上下文，使用独立临时租约离屏预热并等待完成。URL 片段 #cold 关闭预热用于比较。计时用 GPU 查询和结束栅栏，物理屏幕呈现与 AppKit 接入另验。R21 美术试验仅在显式调用 r21_art 时生效。
