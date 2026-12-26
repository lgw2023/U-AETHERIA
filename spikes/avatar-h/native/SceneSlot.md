# 可选的栖光场景

在已验收的 Apple M4 上用独立公钥构建。输出目录和素材都放在仓外。默认构建仍使用原 H01 路径。

```sh
export AETHERIA_BUILD_H_SCENES=1
bash spikes/avatar-h/native/build.sh "$OUT" "$PIN" -DPET_INSTRUMENTATION
export AETHERIA_ENABLE_H_STAGE=1 AETHERIA_H_AVATAR="$SIGNED_BASE"
export AETHERIA_H_SCENE_ROOT="$RESOURCES"
EXPECT_SCENE=1 bash spikes/avatar-h/native/probe.sh "$OUT" "$SIGNED_BASE"
AETHERIA_H_SCENE_ROOT="$OUT/missing" EXPECT_SCENE=0 bash spikes/avatar-h/native/probe.sh "$OUT" "$SIGNED_BASE"
```

`SIGNED_BASE` 指向带同名追加 `.sig` 的 H01 文件。场景目录沿用本机验收包的只读布局，读取 `bundle/1` 至 `bundle/5`、对应签名和 `pin/1` 至 `pin/5`，以及 V01 至 V17 的 mov 和 json（V05 改用 bin）和 stool.bin。使用期间保持该目录不变。启动时校验 H01 版本、签发者、依赖链及媒体清单。附加包缺失或版本不合时保留已验证的 H01。开发宿主移除场景目录环境变量后重启即可回退。

构建脚本在输出目录组合仓内 H6/C2、H6D、H7、H8A、H7C、H8B 和 H9 的源文件与版本补丁。构建机需要 Xcode Metal Toolchain（缺失时用 `xcodebuild -downloadComponent MetalToolchain` 安装）。构建脚本用 `xcrun metal` 和 `metallib` 逐库编译，默认、半身和伴侣包分别携带 1、2、7 个库。发行审计使用同一工具链从仓内源码重新生成摘要，逐项核对 `build.json` 和资源。宿主用内嵌摘要校验并加载同一份字节，缺失或损坏时拒绝对应库。独立源码探针仍可直接编译着色器。运行时无需 patch、仓外代码或剧场进程。

通过“栖光场景”菜单选择站立、坐下、阅读、翻页、撤回翻页、合书倾听、读完本页合书、打开书接读、休息、伸展或两个方向的步态。阅读期间点击桌宠或通过栖光侧栏发起对话与语音口述时，会自动抬眼合书并保留当前行书签；侧栏对话与本机朗读结束后（或手动点选“打开书接读”）自动开书寻回原注视点接读，选择其他姿态会清除挂起书签。步态在当前舞台内播放。任务打断行走时，在下一处可停步的接触帧收步。说话沿用 AudioPose，静音与断流立即闭嘴。邀请只按本次实际绘制的表情强度回执。切换绑定清除面部、视线和记忆脉冲。

驻留表情、衣身、翻页叠层与硬解过渡共用 19.5 MiB 准入额度。完成上一条 Metal 命令后才释放衣身或解码器并换载。两张 448 × 776 桌宠表面和一次邀请回读另计，合计不得超过 24 MiB。运行时报告保守预留总量，探针另报实际计费峰值与进程物理内存峰值。

## Finder 日常伴侣候选版

在仓外新建权限为 0700 的私人交付目录。将签名的 `qiguang-h01.avatar`、`C03/stage.avatar` 和各自的 `.sig` 放入对应位置。使用上面的媒体布局准备可选的 `scene/`。构建工作目录须尚未创建，与交付目录分开。公钥目录提供独立核准的 `h01.pub` 与 `c03.pub`。Python 和缓存沿用原生发行链固定版本。

```sh
python3 -B spikes/avatar-h/native/package_h_candidate.py --companion \
  --delivery "$DELIVERY" --work "$WORK" --trust "$TRUST" --python "$PYTHON" --cache "$CACHE"
python3 -B spikes/avatar-h/native/verify_companion.py "$DELIVERY/U-AETHERIA Companion.app" "$EVIDENCE"
```

打包器先构建标准应用与 DMG，再单独组装并复验 ad-hoc 伴侣包。只复制编译产物、仓内组装的着色器、许可证和公钥。H9 着色器与 Body 共用同一个 Metal 库。原画、角色包和视频都留在应用外。建议把整个交付目录放在用户主目录内。验证前退出已运行的候选版，使用默认侧栏偏好和完整素材。验证脚本通过 LaunchServices 启动，仅为该实例设置独立的 `HOME`、`CFFIXED_USER_HOME` 和 `AETHERIA_STATE=$EVIDENCE/core`，使用全新资料库并确认默认没有空闲采集进程。静置 22 秒后每 5 秒采样一次，默认 180 秒，长稳使用 `--seconds 1800`。核对逐进程生命周期物理峰值 ≤ 500 MiB、Desktop 静息采样最大值 ≤ 300 MiB、三进程单核合计 CPU < 1.2%，通过本机 Host 请求退出并检查清理。`--smoke` 只做短测。

双击应用，首次在独立的 `~/Library/Application Support/U-AETHERIA/Companion/Core` 新库创建名为栖光的本机角色与空会话。已有资料保留原绑定。启动不会开通线上服务。需要联网聊天时，从菜单栏小鱼选「重新启动并设置聊天密钥…」，核对后再使用「文字服务设置…」。语音操作见[侧栏说明](../../avatar/native/SideDock.md)。`companion.plist` 仅记录进程号、舞台与侧栏加载状态、峰值。

- `perch/` 放置 `qiguang-perch-peek.png` 和 `qiguang-dock-rest.png`。其 `expressions/` 包含 perch 的 curious、happy、blink 与 rest 的 listening、thinking、happy、blink，文件名形如 `rest-thinking.png`。两张基础图与七张表情全部载入后，已绑定的会话自动挂载侧栏。缺图或校验失败时用快捷聊天。菜单可选「使用栖光侧栏」或「切回快捷聊天」，选择跨启动保留。切换前先保存草稿。
- 原有 V01–V17 沿用同一摘要。可选 `H9.bin`、V18、V19、V20 的 mov 与 json 共七份，按 WorkMedia 中独立 SHA-256 全部通过才启用换工作装、回日常装和整理领口。任一缺件或摘要错误仅停用这三个动作。整理领口会先切到工作装，坐读和步态会先回日常装。开发探针增加 `EXPECT_WORK=1 WORK_STRESS=1` 可运行 60 轮换装、整理、返回。旧媒体目录可用 `EXPECT_WORK=0 EXPECT_SCENE=1` 验证。
- 开发覆盖按命令行、环境变量、同级目录的顺序选择。`-hAvatar` 对应 `AETHERIA_H_AVATAR`，`-c03Avatar` 对应 `AETHERIA_PACKAGE`，`-sceneRoot` 对应 `AETHERIA_H_SCENE_ROOT`，`-perchRoot` 对应 `AETHERIA_PERCH_ROOT`。侧栏单项路径沿用 `-avatarImage`、`-expandedAvatarImage` 和 `-expressionDir`。可用 `AETHERIA_ENABLE_SIDE_DOCK=0` 或 `AETHERIA_ENABLE_H_STAGE=0` 临时关闭对应能力。

### 可选坐姿抱书

将独立签发的 `H10.bin`、`H10.bin.sig` 和 `pin/6` 一起放在 `scene/` 下。构建机通过 `H10_PUBLIC_KEY` 或伴侣打包器的 `--trust` 目录下的 `h10.pub` 固定独立公钥摘要。未指定时默认不信任任何 H10 签发者。三件全缺沿用放书和取书视频，残缺、验签或结构校验失败仅停用抱书。通过校验后合书保留坐读姿态，共用翻页和凳子的瞬态缓冲。选其他姿态会清除书签。

离线编译器使用 NumPy、OpenCV 和 cryptography。`python3 spikes/avatar-h/h10/compile_h10.py --input "$CROPS" "$SCENE"` 接受四张 RGBA8 裁片和 `registration.json`。按脚本的 `LAYERS` 给出每张同名 PNG 的左上角，按 `POINTS` 给出四角和金星中心，均为 800 × 2080 画布像素坐标。可指定 `--key` 传入外部 P-256 PEM，默认一次性签发。用 `--synthetic` 替换 `--input "$CROPS"` 可生成几何夹具。用 `--verify "$PUBLIC_KEY"` 和场景目录复验。

原生探针用 `EXPECT_SCENE=1 EXPECT_HOLD=1` 验证原位合书、再次打断、读完本页与书签恢复，另设 `HOLD_READBACK` 指向已有的仓外目录可导出五个时刻的 448 × 776 BGRA8 读回。缺省路径用 `EXPECT_HOLD=0`，损坏包再加 `EXPECT_HOLD_FAILED=1`。伴侣验证可加 `--expect-hold` 检查候选应用实际加载状态。
