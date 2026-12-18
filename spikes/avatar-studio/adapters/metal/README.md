# 隔离 Metal 窗口

从同一份本机可信、已校准的 live-review 离线页提取一个角色。只读取内嵌 JSON。准备器以 pose-v1 校验输出，运行时只读取这个适配器的包。不要使用外来包，SHA-256 只检查传输完整性。完整素材、包、测试原件和构建产物保存在仓库外。

在本目录下指定 SSD1 的新目录 `$OUT`、离线页 `$PAGE` 和对应的角色索引 `$INDEX`。需要 macOS、Xcode、Node、Python，像素对照另需本机 Playwright Chromium。

```sh
bash build.sh "$OUT"
node prepare.mjs "$PAGE" "$INDEX" "$OUT/checked.avatar"
node track.mjs "$PAGE" "$INDEX" "$OUT/Track"
python3 test_native.py "$OUT/MetalPreview" "$OUT/checked.avatar"
python3 measure.py "$OUT/MetalPreview" "$OUT/checked.avatar" "$OUT/run"
mkdir "$OUT/compare"
(cd "$OUT/compare" && ../MetalPreview ../checked.avatar compare 1 '{"core_epoch":"00000000000000000000000000000000","presentation_generation":1}')
node compare.cjs "$PAGE" "$OUT/compare"
```

compare.cjs 对照离线页首个角色，取 0、1、2、3 秒预乘像素，报告平均与最大通道差、超差像素和 alpha 128 跨界数。脚本仅拦截大面积偏差。只有 compare 模式把四帧异步拷到共享缓冲区，正常路径只在 GPU 完成后读两个状态字。

## 支持范围

- 仅支持固定单个保护区、刚性单关节图层、正向单侧歪头、双向水平注视、已检呼吸为零和睁眼补绘。离线使用 PoseEvaluator 和 tiltEvaluator 生成中性顶点与四组参考，原生装载逐顶点校验。运行时以解析旋转、局部插值和位移重建。无角色名、画布尺寸、固定部件标识或帧库依赖。未提供自由拖动、行走、口型或生产授权入口。
- Motion.hpp 对应 LivePlayback 的已检子集，使用最近安全提交与 PoseCadence 阈值。居中触碰取最后提交姿态，1.8 秒恢复到当时的空闲目标。signal 模式接收私有 stdin 逐行 JSON，绑定由启动参数独立传入。仅用于测试，不签发显示回执。
- 每次只允许一帧待审。CPU 核对网格、边界、接缝、足底、接管位移和眼部运动。GPU 以透明底独立栅格化遮挡组，并在眼区按中性掩码、补底和深色细节合成。失败停止动画，保留最后安全表面半秒，测试进程退出 8。参照 pt01-studio ff8382e 的 MetalOutput.inc，编码及提交前复核身份和时限。后台 orderOut 使旧表面失效，释放渲染资源，重现时从包重新装载。
- measure.py 四次独立运行。启动加密采样，首个 drawable 回调后预热 3 秒，隐藏再等 1 秒。记录累计进程 CPU、RSS、可见状态、恢复和退出。safe、completed、callbacks、presented 分别表示安全提交、呈现命令完成、ID 匹配回调及非零 presentedTime。回调不证明实际呈现。进程 RSS 不覆盖全部 GPU 或窗口服务器开销。

固定时钟回归另运行 `node gesture.mjs "$PAGE" "$INDEX" "$OUT/Track"`。逐次核对七种状态、接管边沿、歪头和注视，覆盖连续扫掠、长按、拖动、取消、重定向、短按和连击。测试与运行时共用 Attention.hpp，保持已检单侧歪头限制。
