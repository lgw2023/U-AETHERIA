# 隔离 Metal 窗口

从同一份本机可信、已校准的 live-review 离线页提取一个角色。只读取内嵌 JSON。默认准备器校验 pose-v1。栖光的 C03 动作使用下文独立的 --stage 准备路径。不要使用外来包，SHA-256 只检查传输完整性。完整素材、包、测试原件和构建产物保存在仓库外。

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

## F-P1 · 可悬浮的完整画面包

`FLOATMT1` 对应 `float-v1`。离线准备器仅接受已登记的蓝色大肥鱼 Q 版母版。运行时读取角色包的状态表、表情索引、局部替换区、关节、触区和帧轨道。旧 `AVATAR-STUDIO/1` 与 `C03METAL` 沿用各自的绑定与绘制路径。

在本目录使用带 Pillow 的 Python、macOS 和 Xcode。SAMPLE 指向含有 sample.json 的原件目录。OUT 为仓库外的新目录。下列命令只准备本机验证包，原画、导出包和测试输出均不提交。

```sh
umask 077
mkdir -p "$OUT/matrix"
python3 float_pack.py "$SAMPLE" "$OUT/float.avatar"
bash build.sh "$OUT"
xcrun clang++ -std=c++20 -O3 -fobjc-arc -Wall -Werror -framework Cocoa -framework Metal -framework QuartzCore FloatTests.mm -o "$OUT/FloatTests"
"$OUT/FloatTests" "$OUT/float.avatar" Audit.metal "$OUT/matrix"
python3 preview.py "$OUT/MetalPreview" "$OUT/float.avatar"
```

矩阵为 576×768 预乘 BGRA。检查八张正面表情、四轴端点、481 个待机时刻、状态信号、音频静音、打断和动作序列。旧包用同一个 MetalPreview 的 compare 输出逐帧与 R-P3 留存的四张 BGRA 做 cmp。正式宿主只允许通过原有 P-256 签名、隔离渲染和原子导入流程加载。切换前校验所有帧的摘要与覆盖、眼口组合和中性帧。坏候选保留上一个角色。冷启动时无有效包则保留聊天。

### 资产边界

- `lgw/feiyu-r01` 记录 55 个源文件名，53 张不同原件。Q 版有 38 个位置、37 张不同 PNG，含 8 张半身。全身 1086×1448，半身 1086×1260。其余 16 张为类真人。样本清单 SHA-256 为 `917611becf28d90eac76c6021f8c8c761f78e4d1d3382532bef1a82163f3b1ec`。
- `lgw/feiyu-studio-r01` 的母版为全身 E02，SHA-256 为 `07e6f31b72f52f04b656e067eda4d16470d68cd238d76367f351e6cf5ec299d7`。R01 编译包 `6a4dfa88` 的 23 张纹理全部进入旧 pose-v1。包含头、帽、发、眼、嘴、蝴蝶结、领带、衣裙、围裙、袖、手、脚、尾柄、尾鳍和微透明边缘。input 的黑白分区只是归属掩码。编译后的眼嘴和尾鳍与周围像素互斥，没有可单独移开的底图。
- 新包从原始全身图缩至 543×724。使用 E01–E08、吃饭与工作各四张、四向步态的 11 张迈步和过渡图，共 27 张。侧背静立、半身、类真人、社区参考、未验收补绘和第三方绑定均未使用。E02 用 E06 眼区做闭眼停帧、E03 嘴区做说话开合。没有逐级眼睑、音素或独立挥手素材。完整母版共用一个逆采样场，尾柄到鳍尖连续偏移，纵向导数下界 0.8。眼口区底图和替换源都需满足 alpha ≥ 250/255。GPU 同步检查裁边、预乘颜色与上中下覆盖。命中测试仍读最近一次安全提交的单像素，阈值 128。
- 单击身体轮换表情，头部害羞、脸部惊讶、手部或双击轻跃。Option 单击吃饭，Shift 单击工作，Command 单击踱步。对话或邀请可中断动作。音效遵守勿扰和专注状态，朗读默认关闭。邀请使用原宿主的呈现证据与撤销机制。外观切换不更换聊天绑定。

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

C03 收到邀请时暂停步态或书本。日常装挥手，工作装保留当前表情并轻微回应，阅读时使用工作装 W01。仅正面和挥手帧可取证。邀请像素和
drawable 在同一发布命令缓冲中复制。恢复时接续原步态或重新计时当前书页。
移动窗口、重新开始位移或用户输入都会撤销邀请。

## R-P6 栖光 C03

启动配置沿用原来的三个字段 `binary`、`package`、`sha256`。包路径指向准备后的单文件，重新计算这三个文件的摘要。蓝色大肥鱼继续走原来的 pose-v1 准备和检查路径。正式桌宠、邀请回执和默认入口不变。

在此目录用可信的 Lab29 c03-stage-v1 导出和旧帧包构建。以原始金色星饰启动。STAGE 指向 Lab29 first.avatar，可选的 STAGE_GROUP 指向 second.avatar。两者以完整 SHA-256 固定，准备器不读取限制版。准备器需要 Node 及带 Pillow、NumPy 的 Python 3.12 或更新版本。`$PACKS` 放入四个以描述摘要命名的 plist（两套表情及两套书本动作）和已验收的 qiguang-work-reading-c03-wp02-read-raw.png（准备器核对完整摘要）。

```sh
umask 077
bash build.sh "$OUT"
STAGE_GROUP="$GROUP" STAGE_PYTHON=python3 node prepare.mjs "$STAGE" "$PACKS" "$OUT/stage.avatar" --stage
python3 preview.py "$OUT/MetalPreview" "$OUT/stage.avatar"
```

设置 GROUP 后，按住 Command + Option 单击可在原金色、冰蓝单星和冰蓝整组之间轮换。仅使用两版已登记的 variant.textures 与 variant.views，保持原 alpha。正面为每张表情、书页或躯干裁出局部配色，侧面采用左视图和 31 张转出、36 张转回的对应补片。完全遮住发饰的右侧和其余转身帧使用原图。未设置 GROUP 时只提供原色。

前发、侧发、后发和挂饰按 sway.mjs 的四组参数固定 120 Hz 积分，借用现有提交时钟，间隔超过 250 毫秒时重置。正面用原始发层的羽化权重和挂饰局部支点做逆采样，侧身只驱动后发。转身和书页保留原构图。按键、拖动、头部、步态及挥手均馈入同一组振子。常规版释放渲染器时在系统日志中记录纹理池峰值，不记录角色素材或对话。

桌面模式由已有开发配对入口启动。单击轮换日常和工作装表情，停留四秒。双击挥手，拖动调整位置。按住 Option 单击阅读，Shift 单击工作装持书、阅读 2.8 秒再合书，Command 单击请求踱步。空闲 12 秒后首次往返，完成后间隔 45 秒。指针经过会暂停步态，恢复时沿用已提交的脚步。对话优先，倾听时认真，收到 speaking 时使用 E02 配准的开口曲线，结束后收口。朗读时使用实际能量口型，未朗读时沿用说话阶段曲线。正面 E02（含挥手、正面行走）每隔 4 至 9 秒自然眨眼，闭合、停留、张开分别为 85、35、100 毫秒。指针上下左右移动驱动二维注视。双眉随注视、触碰和说话独立变化。

眼眉使用 eyelid.mjs 与 brows.mjs 的配准平面、列曲线、轮廓纠偏和刘海遮罩。R01 局部合成沿用预乘虹膜二维采样、眼裂裁剪和源像素面积降采样。曲线与三倍栅格化的睫线覆盖通过缓冲区传入 Metal。仅日常 E02 的眼眉编辑区与素材逐像素一致，日常与工作 E01、工作 W01 只在瞳孔内部做小幅二维位移，其余保留原画。工作装邀请由同一脉冲驱动呼吸、点头及可用的注视，发布时才消费，撤销时丢弃已提交和候选回应。旧版 stage 包需重新准备。

- 准备器复用 TurnWalker、Overlay、关节解算和嘴型采样，输出控制表、眼口局部图集及独立 PNG。帧表保留所有相位的原始时长与图像引用。全身图准备为 543×724，转身帧保留 564×728，原画坐标用于绑定。原生着色器做插值、遮罩、逆向关节采样和预乘合成。左转使用既有九采样轨道的中性视图交接，右转使用双向各 43 帧。
- 运行时按 C03METAL 文件头选择适配器。只读索引，逐次请求校验压缩数据、尺寸及摘要。按 MTLTexture.allocatedSize 管理 24 MiB LRU，本帧纹理受保护。静立、不可见时清掉非当前纹理。预算不含合成表面、drawable、解码暂存区和系统开销。解码在编码前同步进行。若帧耗时过长，时钟顺延以避免跳过未提交的关键姿态。
- GPU 检查头部、躯干、下身覆盖，拒绝空白、非预乘和不透明裁边。pose-v1 沿用原保护区与眼区审计。点击采样同一个已通过审计的合成面，阈值为 alpha ≥ 128。原生窗口不链接 WebKit 或 JavaScriptCore。

### 专项验收

```sh
xcrun clang++ -std=c++20 -O3 -fobjc-arc -Wall -Werror -framework Cocoa -framework Metal -framework QuartzCore StageTests.mm -o "$OUT/StageTests"
mkdir -p "$OUT/matrix"
STAGE_MATRIX="$OUT/matrix" "$OUT/StageTests" "$OUT/stage.avatar" "$OUT/Audit.metal"
```

只在独立验收目录中用 build.sh 的编译命令加 `-DSTAGE_AUDIT` 构建 Window.mm，并重新固定可执行文件摘要。仪器版在配对的透明 C03 浮窗内投递局部 NSEvent，记录通过审核并提交给 drawable 的 BGRA 帧摘要、动作、缓存和窗口边界。每个进程写一份独立的 stage-PID.jsonl。测试时在浮窗启动约 33 秒后通过快捷聊天提交一条真实对话，持续观测至少 180 秒后退出。运行 `python3 stage_report.py "$TRACE" "$OUT/stage.avatar"` 核对矩阵。StageTests 的 STAGE_MATRIX 输出为 576×768 BGRA 合成面，包含局部眼眉、工作装、四组阻尼正负端点及三种发饰的视角对照。冷切换计时包含从取帧、解码、GPU 审计到提交呈现命令的时间，未测物理屏幕发光时刻。常规版本不投递测试事件，仅在主动邀请取证时回读对应帧。

### 快捷聊天的回合表情

自然对话可在正文开头返回一个 `<face:值>`。流适配器在 SDK 和响应证据前分离这个头，只有通过原有验证、完成提交的在线回复能把枚举交给当前会话的投影。恢复、重新绑定和旧版本消息不重放。此字段不授予共享情绪或长期记忆权限，`style` 仍由原授权决定。

可选的 `turnExpression` 对应如下。缺失或非法时沿用当前动作。静默展示约 5 秒，朗读期间随当前回合续投，停播后释放。每包继续独立校验 2000 ms 上限，邀请不携带此字段。

| 标签 | 日常 | 工作 |
| --- | --- | --- |
| neutral | E02 | W01 |
| happy | E01 | E01 |
| surprised | E03 | E07 |
| shy | E04 | E01 |
| pout / annoyed | E05 | E07 |
| warm_laugh | E06 | E01 |
| serious | E07 | E07 |
| sad / comfort | E08 | E07 |

同装静止表情用 180 ms 混合过渡。

`float-v1` 也使用上表的日常槽序。运行时通过签名清单的 `rig.faces` 取纹理，槽 0–7 依次对应 E02、E01、E03、E04、E05、E06、E07、E08。已有 FLOATMT1 包无需重建。回合表情只覆盖脸，姿态和浮动仍来自当前状态。语音能量驱动起伏，局部嘴型替换仅在已配准的 E02 上使用。静默时可轻触打断，续包不恢复被打断的脸。正常结束在 180 ms 内淡回当时的状态，失效、换指令和邀请立即停止使用旧图。记忆点头、待审提示和语音采样独立计算。姿态版角色继续使用原动作。

## F-P2 · 独立眼口图集

`float-v1` 可选能力 `rig.portrait = "portrait/eyes-lips-v1"`。缺省保持 F-P1 的供体与姿态路径。该键只能指向独立的 1152 × 1152 图集，不能充当全身表情或动作帧。原始包、渲染器、签名和 24 MiB 纹理池继续共用。未给旧包增加默认能力。

在本目录执行。P0 指向六个分组的共同父目录，须有 E1、E2、M1 至 M4 各自的 layers 子目录。使用 Pillow、NumPy、psd-tools。构建前核对 61 张 PNG 与 E1 PSD 的组合摘要，从 PSD 读出两张原位眼裂组蒙版。输出目录使用仓库外的空目录。

```sh
mkdir -p "$OUT/matrix"
python3 float_pack.py "$SAMPLE" "$OUT/portrait.avatar" --portrait "$P0"
xcrun clang++ -std=c++20 -O3 -fobjc-arc -Wall -Werror -framework Cocoa -framework Metal -framework QuartzCore FloatTests.mm -o "$OUT/FloatTests"
"$OUT/FloatTests" "$OUT/portrait.avatar" Audit.metal "$OUT/matrix"
python3 portrait_check.py "$OUT/matrix"
python3 portrait_routes_check.py "$OUT/FloatTests" "$OUT/portrait.avatar"
bash ../../../avatar/native/audio_tests.sh
bash ../../../avatar/native/build.sh "$OUT/trace" -DSTAGE_AUDIT -DPORTRAIT_AUDIT
```

实窗检查使用独立临时资料目录、上节的原生宿主运行环境和新包。仅联用上述两个测试宏时，宿主使用 AVAudioEngine 离线输出设备，驱动系统中文 AVSpeech、双向指针、透明处点击及第二次朗读中断。运行至少 16 秒，正常退出后执行 `python3 portrait_check.py "$OUT/matrix" --window "$OUT/trace/stage-$PID.jsonl"`。需要已安装的本机普通话语音。测试构建不用于分发。

- 图集按每行三格、每格 384 × 192 原像素排列。0–2 是补底与遮挡、眼白和虹膜，3–14 是四档上下睑与眼裂，15 是眉，16 用 Alpha 保存逐列睑线中心，17 是肤底和七种嘴型。仅 E02 注册了独立眼部。其余表情保留自己的眼神，朗读时仍可切换嘴型。吃饭、工作与步态按原轨道播放。
- 眼裂随睑线连续变形，虹膜高光整体在遮罩内移动。原画右下为正，水平和垂直行程分别限制为 ±7、±4 原像素。闭眼约 116 ms，停留 34 ms，睁眼约 126 ms。最终合成保留底图 Alpha。嘴型统一锚定 E02 闭口中心 (545.5, 596.5)，先对齐尺寸、再按权重混合。发音顺序为闭口、微开、A、I、U、E、O。
- 音频生产端每 10 ms 分析最近 30 ms 的 PCM，按 12 个对数频带与本机普通话元音样本的归一化谱形做近似匹配。低置信度或轻声过渡用微开，静音、停读与打断立即收口。播放线程按已消费样本取对应标签，不预测未来发音。未使用文本时间估计、麦克风或新增云端请求。这是视觉近似，未对其他音色或语言保证逐音素准确率。

### F-P3 · 接入前的原件盘点与回归边界（2026-12-20）

核对本机原件与两处 Drive 交接清单，六组共 7 个 PSD、61 张 PNG 的 SHA-256 全部相符。下表尺寸指现有参考画布。缺件组保持原画，不跨表情或跨服装套用分层。

| 目标 | 已有文件或目录（相对各自交接包） | 尺寸 | 仍需画师提供 |
| --- | --- | --- | --- |
| 大肥鱼 E01、E03–E08 | 样本清单 `sample.json` 中的 `full/E01`、`full/E03` 至 `full/E08` 均为单帧 RGBA。P0 的 E1 睁眼、E2 眨眼两组均按 E02 配准 | 1086 × 1448 | 每张脸各自的左右眼补底、眼白、完整虹膜与高光、上下睑、眼裂蒙版和刘海遮挡。睁眼、约 1/3、2/3 和全闭需原位对齐。E06 保留闭眼笑的默认姿态 |
| 大肥鱼挥手 | R01 的 E02 静态 PSD，含手与袖口可见区域 | 1086 × 1448 | 肩后衣身补底、上下臂、袖口前后片、手掌，附抬手、摆动和收手姿态 |
| 大肥鱼尾鳍 | R01 的 Tail、Fluke 静态分区 | 1086 × 1448 | 尾柄、鳍根补底、分层尾鳍，附中位、两端和回中关键帧及循环时序 |
| 栖光 C03 工作装挥手 | W01 工作装整图和持书、合书姿态。手势 PSD 对应日常装 | 1086 × 1448 | 按 W01 配准的衣身补底、袖口、手臂与手掌，附挥手关键姿态和遮挡顺序 |

请交付可编辑 PSD 或原位透明 PNG 组，标明画面左右、支点、层序与参考母版。单张合成预览不能用于绑定。

### F-P3 P0 · R01 眼部试绑

在 F-P2 的本机准备环境中，EYES_ZIP 指向验收过的原始 F-P3-P0-Eyes-Codex-R01.zip。工具先核对整个 ZIP 的 SHA-256 和各组母版摘要，再按原位读取每组 34 张 PNG。不要重压缩或修改原件。省略 `--eyes` 保持原 v1 行为。表中的 P1 动作仍缺原件。

```sh
mkdir -p "$OUT/bound"
python3 float_pack.py "$SAMPLE" "$OUT/bound.avatar" --portrait "$P0" --eyes "$EYES_ZIP"
"$OUT/FloatTests" "$OUT/bound.avatar" Audit.metal "$OUT/bound"
python3 portrait_routes_check.py "$OUT/FloatTests" "$OUT/bound.avatar"
xcrun clang++ -std=c++20 -O2 -fobjc-arc -Wall -Werror -framework Cocoa -framework Metal -framework QuartzCore FaceTests.mm -o "$OUT/FaceTests"
"$OUT/FaceTests" "$STAGE" "$OUT/bound.avatar" "$OUT/float.avatar"
```

可选的 `rig.eyeAtlases` 按七张全身图的键注册各自的 1152 × 1152 图集，E02 沿用 `rig.portrait`。每组只复用第 17 格的口型。纹理按需进入原 24 MiB 池。E06 对应闭眼供体，采样强制 C100，含发音和退场。没有开放推定睁眼的产品开关。其余表情共享眨眼时钟，退场与当前表情分别采样再混合。动作轨道保持整帧。

`FloatTests` 按绑定检查静默与口型联动、双眼九向输入、四档开合、眼裂外变化、全闭残留和退场首帧。旧包未配准槽与各轨道步必须整帧静止。新包增加 96 个 `eye槽_开合_方向.bgra` 样本，方向 0、1、2 依次为左下、居中、右上。单独保存新包的全部 144 帧，旧 139 帧仍用原包核对。路由测试向每个表情槽与每条轨道的每一步逐一注入所有图集，要求在输出帧前拒绝。

## Q 版共用互动验收

`FaceBinding` 从已验证的适配器、眼口图集、当前表情和动作帧选择可见通道。侧面、整张动作帧和未配准的眼睛沿用原画。绑定时检查眼裂的覆盖、左右分区、上下睑顺序与嘴部补底。透明边缘保留原始 Alpha。渲染器不读角色名称。

| 资源类型 | 眼部 | 口部 | 朗读打断动作后 |
| --- | --- | --- | --- |
| C03METAL | 正面分层及部分表情的瞳孔局部位移 | 原有双排 17 级 | 保留读书页和衣装，步态按包内 resume 恢复 |
| FLOATMT1 含 portrait | 注册正脸眼裂与虹膜 | 七种口型 | 取消当前动作，下次明确触发从首帧开始 |
| FLOATMT1 基础版 | 原有局部供体 | 注册正脸供体 | 与含 portrait 的动作规则相同 |

两个方向的视线同步回到角色自己的待机轨迹。窗口不可见期间暂停视觉时钟，音频和指令有效期继续走时。播放结束或替换后，尚未发布的旧语音帧失效。新语音从闭口权重开始，不能混入前一段的元音。pose-v1 仍按原有独立路径绘制。

在本目录运行下列专项。OUT 指向仓外目录，STAGE、PORTRAIT、DONOR 分别指向本机已验收的三个原包。18 项遮挡反例只改写测试进程的内存副本。

```sh
mkdir -p "$OUT"
xcrun clang++ -std=c++20 -O2 -fobjc-arc -Wall -Werror -framework Cocoa -framework Metal -framework QuartzCore FaceTests.mm -o "$OUT/FaceTests"
"$OUT/FaceTests" "$STAGE" "$PORTRAIT" "$DONOR"
bash ../../../avatar/native/audio_tests.sh
bash ../../../avatar/native/build.sh "$OUT/window" -DSTAGE_AUDIT -DPORTRAIT_AUDIT -DSHARED_INTERACTION_AUDIT
```

使用前文的独立原生测试环境，依次以 STAGE、PORTRAIT 为 AETHERIA_PACKAGE，分别使用新的 AETHERIA_STATE。每个实窗首帧发布后运行至少 17 秒再正常退出。测试向自己的窗口发送指针与 Option 单击，调用本机中文朗读两次并中断，在 8.6 秒至 9.35 秒短暂收起本测试窗口。只在测试构建设置首轮眨眼时点，保留各包自身曲线。检查已发布帧的摘要、可见性、视线、嘴型、恢复页及纹理峰值。全部测试宏均不用于发行。

```sh
python3 shared_window_check.py "$OUT/window/stage-$STAGE_PID.jsonl" "$OUT/window/stage-$PORTRAIT_PID.jsonl"
```

## P1 local arm and fluke trial

Codex 画师流程制作新稿。原件、PSD、定位和 SHA-256 在独立交接目录，仓库不包含图稿或可发行包。下列命令在本目录执行。ART 指向解压后包含 A、B、C 的目录。P0 和 STAGE 是原先的完整外置包。OUT 为空的仓库外目录。打包使用制作环境的 Pillow 11.3.0，页摘要绑定到该次编码。

```sh
python3 inset_pack.py "$P0" "$ART" "$OUT/front.avatar"
python3 inset_pack.py "$STAGE" "$ART" "$OUT/work.avatar"
xcrun clang++ -std=c++20 -O2 -fobjc-arc -Wall -Werror -framework Cocoa -framework Metal -framework QuartzCore InsetTests.mm -o "$OUT/InsetTests"
"$OUT/InsetTests" "$OUT/front.avatar" "$OUT/work.avatar" Audit.metal "$OUT"
python3 inset_rejections.py "$OUT/InsetTests" "$OUT/front.avatar" "$OUT/work.avatar"
```

* The optional v2 index retains each adapter's v1 plates. Separate contiguous PNG records hold eight half-scale crops each, in four columns. The loader pins the ordered surface and page digests, validates decoded contacts and keeps the page namespace out of clip routes. Legacy packages use v1 without insets.
* A hand tap or double click starts a 32-step rise, two sweeps over 16 poses and a reversed return. A live invitation uses one sweep and remains cancellable. Candidate timing advances on publication. W01, E01 and E07 work surfaces keep their face and book state. The original daily wave remains separate.
* A 32-key front loop runs at 20 keys/s. Side, back and whole-action plates keep their original silhouettes. On return the loop starts near neutral. Avatar geometry, eyes and live lips still use the production pipelines. The same 24 MiB Metal budget covers every page.
* The external negative suite corrupts contacts and order with rebuilt PNG digests, plus version, range, size and surface registration. The Metal test saves 128 independent BGRA keys, checks 128 individual contact losses and compares the face region during fades and speech.

## 发布时延与恢复（本机 M4）

聊天壳接口见 [HOST.md](HOST.md)。常规构建不包含逐帧计时。给原生 build.sh 传入 `-DMETAL_PROFILE`，将单进程 stderr 留在仓外，再用 `python3 profile_frames.py trace.log` 汇总最近秩 p50、p95、p99、max。日志只写数值计时、计数、槽位和姿态编号。

- 发布间隔按相邻成功 commit 计算，beforeCandidate 包括下一次候选开始前的主动降频、退帧、主线程等待和不可见期。不要把跨休眠的间隔计作连续动作抖动。
- decode 含读取和校验，upload 含驱逐、分配和写入。命中帧两者为零，OnMiss 仅统计发生缺失的帧，atlasDecode 是装入 1152² 图集时的整帧解码。composeCPU 是编码扣除上述两项，composeGPU 是首个命令缓冲区执行时间，含审计。auditRoundTrip 与 GPU 时间重叠，mainQueue 是审计完成至主线程恢复。
- nextDrawable 计取表面等待，submit 计 presentDrawable 和 commit 调用。presentCallback 从提交开始计至回调到达，displayGap 只使用正的 presentedTime。没有可信时间戳就不报告物理显示间隔。

在本目录用下列独立夹具复测。OUT 指向空的仓外目录，FRONT、WORK 指向两份已验收的 P1 包。夹具只接入原生渲染窗口，合成桌面同伴和动作输入。edges 会让测试窗口短暂进入全屏，切换图层比例，隐藏并唤回窗口，反复重建表面。只读本窗口发布的纹理，不捕获桌面或改变系统设置。

```sh
xcrun clang++ -std=c++20 -O2 -fobjc-arc -Wall -Werror -DNATIVE_DESKTOP -DMETAL_PROFILE \
  -framework Cocoa -framework Metal -framework QuartzCore -framework AVFoundation CloseoutTests.mm -o "$OUT/test"
cp Audit.metal "$OUT/"
for package in "$FRONT" "$WORK"; do
  "$OUT/test" "$package" edges 2>"$OUT/$(basename "$package").edges"
  "$OUT/test" "$package" 180 2>"$OUT/$(basename "$package").log"
  python3 profile_frames.py "$OUT/$(basename "$package").log"
done
```

压力模式每约 250 ms 切换表情，反复触发挥手，分别进入 363 ms 和 2.13 s 的 AppKit 事件跟踪模式。TRACK 记录进入、退出和期间发布数。RESOURCE 记录经过秒数、累计进程 CPU 秒数、RSS MiB、池内字节数和可见性。正式全应用资源测试仍需单独计入 Core 等子进程。
