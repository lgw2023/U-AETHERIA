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

- 仅支持固定单个保护区、刚性单关节图层、正向单侧歪头、双向水平注视、已检呼吸为零和睁眼补绘。离线使用 PoseEvaluator 和 tiltEvaluator 生成中性顶点与四组参考，原生装载逐顶点校验。运行时以解析旋转、局部插值和位移重建。无角色名、画布尺寸、固定部件标识或帧库依赖。拖动改变注视和歪头，标题栏可移动窗口。行走、音素口型和默认桌宠接管尚未接入。
- Motion.hpp 对应 LivePlayback 的已检子集，使用最近安全提交与 PoseCadence 阈值。居中触碰取最后提交姿态，1.8 秒恢复到当时的空闲目标。signal 模式接收私有 stdin 逐行 JSON，绑定由启动参数独立传入。signal 保留为短测。并行预览通过相同校验器接收信号，不签发显示回执。
- 每次只允许一帧待审。CPU 核对网格、边界、接缝、足底、接管位移和眼部运动。GPU 以透明底独立栅格化遮挡组，并在眼区按中性掩码、补底和深色细节合成。失败停止动画，保留最后安全表面半秒，测试进程退出 8。参照 pt01-studio ff8382e 的 MetalOutput.inc，编码及提交前复核身份和时限。后台 orderOut 使旧表面失效，释放渲染资源，重现时从包重新装载。
- measure.py 四次独立运行。启动加密采样，首个 drawable 回调后预热 3 秒，隐藏再等 1 秒。记录累计进程 CPU、RSS、可见状态、恢复和退出。safe、completed、callbacks、presented 分别表示安全提交、呈现命令完成、ID 匹配回调及非零 presentedTime。回调不证明实际呈现。进程 RSS 不覆盖全部 GPU 或窗口服务器开销。

固定时钟回归另运行 `node gesture.mjs "$PAGE" "$INDEX" "$OUT/Track"`。逐次核对七种状态、接管边沿、歪头和注视，覆盖连续扫掠、长按、拖动、取消、重定向、短按和连击。测试与运行时共用 Attention.hpp，保持已检单侧歪头限制。

## 可选并行预览

运行 `python3 preview.py "$OUT/MetalPreview" "$OUT/checked.avatar"` 可独立看空闲与指针反应，关闭浮窗即退出。扫掠跟随、拖动、连击、离开取消会回到当前基础动作。按下时异步读取上次安全提交的一像素，以 alpha ≥ 128 判定命中，边沿按到达顺序处理。仅浮窗接收事件，不读取桌面。用 `python3 test_pointer.py "$OUT/MetalPreview" "$OUT/checked.avatar"` 在已检角色、448×160 和 152×368 合成刚性包上复验。

A 侧开发会话可显式启动 `asyncio.create_task(metal_preview.follow(projection, binary, package))`，传入本次独立的 AvatarProjection。切换、撤权或退出时取消并等待任务，子进程关闭输入后退出，随后退休表面。只传八字段快照和独立启动绑定，不继承模型密钥。无命令时发送 null 查询，旧信号到期失效。新快照使未提交的旧帧失效。displayed 表示安全提交的快照序号。可见窗口内另计命令完成、呈现回调与非零时间。

在仓库根目录用 `python3.12 -B -m m0.tests.avatar_signal_window "$OUT/MetalPreview" "$OUT/checked.avatar"` 复用 A 侧合成测试。状态变化包括经授权的情绪风格、倾听、说话节律、空闲和一次已展示邀请。直接交互打断邀请，同一事件不重播。两种入口均不安装或替换默认桌宠。

### Shared coverage and optional regions

The offline compiler reads the checked entry only. An explicitly empty selection
loads at neutral. Shared allocation uses premultiplied additive composition and
checks cross-layer coincident vertices within 1e-4 px on every pose. Eye atlas,
backing and patch passes require an eye binding. Each fixed protected region
must independently contribute a nonempty reference and lose no covered pixels.
The second 32-bit status word is a bit mask of those references (maximum 32).
With an explicit empty region list the composite must still be nonempty.
