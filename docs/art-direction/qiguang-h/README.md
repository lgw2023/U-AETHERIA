# 栖光 H 系列 · 独立 Metal 半身预览

[H8A 架构冻结 · 全身与衣装契约](h8-fullbody.md) · [H8A 结项 · R3 自然松弛站姿](h8a-front.md) · [二次考古与 H04 层表](h8-evidence.md) · [公开量尺](h8-ruler.svg)

[H6D 已结项 · 微转头与 Retina 签收](h6d.md) · [历史测量](h6d-history.md) · [双锚精绘单](h6d-art.md)

[H7 已结项 · H7A 桌边阅读与 H7B 翻页、打断和书签接读](h-stage-v2.md) · [H03 / H10 资产对照](h7-h10.md) · [H7 精绘任务与附件顺序](h7-art.md)

[H6 · 十二表情与 C2 九态口型结项](h6-expressions.md)

[H5 · H01 v1.0 发行规格和私有签发](h5-release.md)

[H3 真实签名包桌面预览与验收](h3-life.md)

## H0 合成预览

[冻结契约](h-stage-v1.md) · [H1 出图单](h1-brief.md) · [沙盒源码](../../../spikes/avatar-h/)

H0 使用合成占位角色。八个独立绘制层从后发到垂饰按深度提交，眼裂裁剪、视线、唇线、肩颈和发饰在 Metal 中连续求值。图形只用于验证接口和运动。真实分层和签名包使用单独启用的 [H2 离屏验收流程](h2-signed-stage.md)。主应用保持独立。

## 本机使用

在已安装 macOS 命令行开发工具、支持 Metal 的 Mac 上从仓库根执行。输出放在新目录，保留可执行文件旁边的 Preview.metal。无需额外依赖，不启动任何对话服务，不需要角色包、录屏或辅助功能授权。

```sh
OUT="$(mktemp -d /Volumes/SSD1/h0.XXXXXXXX)"
bash spikes/avatar-h/build.sh "$OUT"
"$OUT/HPreview"
```

透明浮窗出现在主屏可用区右下侧。鼠标移入跟随，移出平滑回到状态目标，单击触碰，右键可选固定状态、自动循环、减少动态或退出。系统减少动态始终优先。固定状态便于调试，自动循环每 3 秒切换一次。

```sh
"$OUT/HPreview" --state listening
"$OUT/HPreview" --state speaking --reduce-motion
"$OUT/HPreview" --simulate > "$OUT/cycle.jsonl"
"$OUT/HPreview" --simulate --state thinking --seconds 4
"$OUT/HPreview" --test
"$OUT/HPreview" --samples "$OUT"
```

模拟器使用单调时间步，默认 18 秒一轮，输出每秒 30 个 JSON 样本及结束时刻。指定状态时无合成视线输入。模拟模式不建窗、不初始化 Metal。样本导出从自有离屏纹理生成六张独立检查图，拒绝覆盖同名文件。窗口模式提供 --seconds 时自动退出，启用合成指针并让鼠标穿透，方便无人值守验收。

## 独立复验

```sh
python3 -B spikes/avatar-h/verify.py "$OUT/quick"
python3 -B spikes/avatar-h/verify.py "$OUT/residency" --seconds 1800
```

每次指定不同的仓库外新目录。短测覆盖状态、重放、无效输入、积分稳定性、长间隔、减弱动态及恢复、分层像素、1×/2×、透明边缘、实窗和进程清理。完整常驻需连续 1800 秒。window.json 记录墙钟起止、单调时长、提交数、最大回调间隔、系统减少动态下的静帧数、CPU 与 RSS 和退出结果，window.jsonl 保留采样。frames 是提交给 drawable 的次数，不能据此推算显示器实际刷新率。开启系统减少动态时只在姿态改变时提交，动态像素另用离屏测试验证。

主线回归另在同一干净提交执行 `python3 scripts/local_checks.py`。不把 H0 添加到默认构建、测试脚本或现有角色适配器。
