# 隔离 Metal 窗口

从同一份本机可信、已校准的 live-review 离线页提取一个角色。只读取内嵌 JSON。准备器以 pose-v1 校验输出，运行时只读取这个适配器的包。不要使用外来包，SHA-256 只检查传输完整性。完整素材、包、测试原件和构建产物保存在仓库外。

在本目录下指定 SSD1 的新目录 `$OUT`、离线页 `$PAGE` 和对应的角色索引 `$INDEX`。需要 macOS、Xcode、Node、Python，独立校准和像素对照另需本机 Playwright Chromium。

```sh
bash build.sh "$OUT"
node prepare.mjs "$PAGE" "$INDEX" "$OUT/checked.avatar"
node track.mjs "$PAGE" "$INDEX" "$OUT/Track"
python3 test_native.py "$OUT/MetalPreview" "$OUT/checked.avatar"
python3 measure.py "$OUT/MetalPreview" "$OUT/checked.avatar" "$OUT/run"
mkdir "$OUT/compare"
(cd "$OUT/compare" && ../MetalPreview ../checked.avatar compare 1 '{"core_epoch":"00000000000000000000000000000000","presentation_generation":1}')
node compare.cjs "$PAGE" "$OUT/compare" "$INDEX" "$OUT/checked.avatar"
```

compare.cjs 对照离线页指定的角色，取 0、1、2、3 秒预乘像素，报告平均与最大通道差、超差像素和 alpha 128 跨界数。脚本仅拦截大面积偏差。只有 compare 模式把四帧异步拷到共享缓冲区，正常路径只在 GPU 完成后读两个状态字。

## 支持范围

- 刚性包沿用单侧歪头、双向注视、呼吸归零和睁眼补绘。离线使用 PoseEvaluator 和 tiltEvaluator 生成中性顶点与四组参考，原生装载逐顶点校验。运行时以解析旋转、局部插值和位移重建。无角色名、画布尺寸、固定部件标识或帧库依赖。拖动改变注视和歪头，标题栏可移动窗口。行走、音素口型和默认桌宠接管尚未接入。
- Motion.hpp 对应 LivePlayback 的已检子集，使用最近安全提交与 PoseCadence 阈值。居中触碰取最后提交姿态，1.8 秒恢复到当时的空闲目标。signal 模式接收私有 stdin 逐行 JSON，绑定由启动参数独立传入。signal 保留为短测。并行预览通过相同校验器接收信号，不签发显示回执。
- 每次只允许一帧待审。CPU 核对网格、边界、接缝、足底、接管位移和眼部运动。GPU 以透明底独立栅格化遮挡组，并在眼区按中性掩码、补底和深色细节合成。失败停止动画，保留最后安全表面半秒，测试进程退出 8。参照 pt01-studio ff8382e 的 MetalOutput.inc，编码及提交前复核身份和时限。后台 orderOut 使旧表面失效，释放渲染资源，重现时从包重新装载。
- measure.py 四次独立运行。启动加密采样，首个 drawable 回调后预热 3 秒，隐藏再等 1 秒。记录累计进程 CPU、RSS、可见状态、恢复和退出。safe、completed、callbacks、presented 分别表示安全提交、呈现命令完成、ID 匹配回调及非零 presentedTime。回调不证明实际呈现。进程 RSS 不覆盖全部 GPU 或窗口服务器开销。

固定时钟回归另运行 `node gesture.mjs "$PAGE" "$INDEX" "$OUT/Track"`。逐次核对七种状态、接管边沿、歪头和注视，覆盖连续扫掠、长按、拖动、取消、重定向、短按和连击。测试与运行时共用 Attention.hpp，刚性包保持已检单侧歪头限制。

## 可选并行预览

运行 `python3 preview.py "$OUT/MetalPreview" "$OUT/checked.avatar"` 可独立看空闲与指针反应，关闭浮窗即退出。扫掠跟随、拖动、连击、离开取消会回到当前基础动作。按下时异步读取上次安全提交的一像素，以 alpha ≥ 128 判定命中，边沿按到达顺序处理。仅浮窗接收事件，不读取桌面。用 `python3 test_pointer.py "$OUT/MetalPreview" "$OUT/checked.avatar"` 在已检角色、448×160 和 152×368 合成刚性包上复验。

A 侧开发会话可显式启动 `asyncio.create_task(metal_preview.follow(projection, binary, package))`，传入本次独立的 AvatarProjection。切换、撤权或退出时取消并等待任务，子进程关闭输入后退出，随后退休表面。只传八字段快照和独立启动绑定，不继承模型密钥。无命令时发送 null 查询，旧信号到期失效。新快照使未提交的旧帧失效。displayed 表示安全提交的快照序号。可见窗口内另计命令完成、呈现回调与非零时间。

在仓库根目录用 `python3.12 -B -m m0.tests.avatar_signal_window "$OUT/MetalPreview" "$OUT/checked.avatar"` 复用 A 侧合成测试。状态变化包括经授权的情绪风格、倾听、说话节律、空闲和一次已展示邀请。直接交互打断邀请，同一事件不重播。两种入口均不安装或替换默认桌宠。

## 共享覆盖与独立校准

共享包按预乘颜色相加。默认只读原页已检配置，空配置保持中性。以下命令只适用于已有固定关节权重、原已检幅度为零、绑定为归一化歪头或呼吸的共享包。使用新的输出文件名，保留同名 .calibration.json 在本机。

```sh
node prepare.mjs "$PAGE" "$SECOND" "$OUT/shared.avatar" --calibrate
node track.mjs "$PAGE" "$SECOND" "$OUT/MetalPreview" "$OUT/shared.avatar"
```

准备器在离线 Chromium 中运行本仓 Studio 评估器和覆盖检查。仅在搜索副本中使用参数定义域，分别探测正负方向，再搜索组合。从组合幅度的 80% 开始，依次尝试 50%、25%、12.5%。每档须通过 241 帧边界和 481 帧空闲轨迹。找不到安全组合时保留中性。新幅度只写入原生包，源页和原绑定不变。像素对照传入共享包路径和对应索引，仅在内存中为 Studio 应用同一幅度。

原生端从关节树和固定权重计算单个旋转与竖直平移的系数，拒绝旋转关节下游的平移、额外控制器、未知关节和偏移超限。装载时用中性、各轴端点和组合角点逐顶点核对 PoseEvaluator。每帧检查所有跨层共点距离 ≤ 1e-4 px、接缝和足底。没有眼区时注视保持零，跳过眼区分配和补绘。每个固定保护区独立检查非空参考与零丢失，8 字节状态的第二个字保存最多 32 个保护区的位图。明确声明零个保护区时仍检查合成图非空。采样不能穷尽所有姿态，任何运行时审计失败均停止提交。


共享包的双向转头和呼吸沿用 LiveAttention。校准区间只缩放输出，PoseCadence 以原绑定量程比较最近安全提交。回放使用同一个 MetalPreview 的离屏诊断入口，每次检查 GPU 状态和姿态、手势、接管边沿。额外运行以下指令复验第二套完整样本的 2,133 个顶点、1,188 对跨层共点、保护区拒绝、信号到期、透明区未命中和双向扫掠。

```sh
python3 test_native.py "$OUT/MetalPreview" "$OUT/shared.avatar"
python3 test_pointer.py "$OUT/MetalPreview" "$OUT/shared.avatar"
python3 preview.py "$OUT/MetalPreview" "$OUT/shared.avatar"
```

独立浮窗只接收本地指针操作。A 侧信号仍按原八字段输入。共享样本缺少眼区，倾听与投入状态保留信号语义，单纯的注视变化不计入可见调制。说话节律使用已有歪头与呼吸，邀请脉冲复用已校准歪头。未接入音频或口型。

## 透明桌面邀请验收

仅[配对开发模式](../../../../m0/README.md#开发预览的透明桌面模式)启用。窗口的
`displayed` 是已提交快照序号，`.alive` 只触发配对。Core 在同一事件的已验证认领上
合并两份证据，才写入 `displayed_at` 和原四阶段。SQLite 表和八字段 AvatarSignal 保持原样。

- Metal 从扣除自主运动和情绪调制后的邀请增量中取非零帧。通过网格和 GPU 审计后，在同一
  blit 中拷贝至 drawable 和临时 BGRA 缓冲。匹配 drawable ID 的回调与命令完成可以先后到达。
  帧号、事件、信号序号、窗口代次、当前绑定和时限必须一致。
- `metal/invite-presented` 需要正的 presentedTime。时间为零时须由同一窗口的 AppKit 视图将这份
  合成像素实际绘至屏幕，检查完整绘区并刷新，再按 `metal/invite-redraw` 记录。单独的零值
  回调无法通过。只读取本进程生成的纹理。摘要覆盖像素 SHA-256、事件、窗口、帧及来源。
- AppKit 检查文字绘制、同屏、活动 Space 与窗口可见性。结算前 Core 重新请求快照，
  在事务中核对两进程存活和按本帧摘要登记的可撤销绘制标记。遮挡按系统窗口可见标记判定，
  不检测局部像素遮挡。进程间没有共享的窗口提交事务。正常撤销用通知，异常退出由短时检查
  兜底。气泡存续时每 40 ms 检查，联系中断 550 ms 即撤窗。主线程被挂起时只能在恢复后执行。
  失效事件不补播。最终结果看 Core 账本，单独记录自然邀请、受控调度和资源测量。

从仓库根在独立目录复验。使用已校验的本地包、各次构建重新固定摘要的私有配置和全新输出目录。

```sh
python3.12 -B -m unittest m0.tests.test_dev_metal m0.tests.test_avatar_signal m0.tests.test_metal_receipt
xcrun clang++ -std=c++20 -framework AppKit spikes/avatar/tests/MetalInviteFixture.mm -o "$OUT/geometry"
"$OUT/geometry"
bash spikes/avatar/apple/build.sh macos "$OUT/pet" pet instrumentation
PET="$OUT/pet/AetheriaPet.app/Contents/MacOS/AetheriaPet"
PYTHONPATH="$PWD" python3.12 -B spikes/avatar/pet/metal_invite_acceptance.py "$OUT/paired" "$CONFIG" "$PET" paired
```

同一命令改用新目录和末参数 `disconnect` 测子进程退出。按 build.sh 分别给 Window.mm 增加
`-DMETAL_INVITE_DRAG`、`-DMETAL_INVITE_AUDIT_FAULT`，各自固定配置后用 `drag`、`fault`。
插桩只向独立窗口发本地事件。paired 检查继续聊天、跳过文字绘制、原因、关闭、暂停、
丢失首次写回复后只读确认，以及暂挂本次子进程后的回退和重配。全部使用十秒 mock 调度。
