# H6 栖光十二表情与独立 Metal 验收

## 范围与版本

[H6 预览](../../../spikes/avatar-h/h6)以 [H01 v1.0](h5-release.md) 为身份基线和回退路径。原签名、原件与 v1 加载器保持冻结。H6 额外校验 H01 固定公钥、包体、独立 H6 签发人和签名，检查二进制清单、四页图集、脸部坐标、槽位顺序、重叠和边缘复制。任一失败即退出。私有输入、切片、签名包、密钥与完整验收数据一律留在仓外。

| 版本 | 内容与边界 |
| --- | --- |
| v1 | 既有九项形变预览、自然眨眼与打断测试 |
| v2 三板 | E01 原样，E06 保留上视遮挡与反光。A、B、C1 局部配准得到十种表情。语音占位沿用原开口轨 |
| v2 口型候选 | 单独签发。仅第三页的九个预留槽换为重绘 C2，保持三板表情和版面。合成事件驱动，不接语音服务 |

H6 不接入主应用、R、Core、安装包或默认发行脚本。PR 维持 Draft。H6D、H7 后续单独裁决。H8A、H7C、H8B、H8C 的全身、坐凳下体、步态与工作装归档至 H-v3。

## 配准与动态

| 板 | 从左到右、从上到下 | 验收重点 |
| --- | --- | --- |
| A | E04 闭眼浅笑、E09 害羞、E12 困倦、E02 温柔微笑 | 弯月笑睫与自然闭合分轨。E09 只留上睑，瞳孔跟随独立斜下视线，提取一份手绘颊色调透明度。E12 保留弧形重睑与原口型。E02 收下睑、提唇角 |
| B | E07 疑惑、E10 关切、E05 倾听、E11 守望 | 刘海遮挡下的非对称眉与内眉，保留放松唇线。E05 配轻微点头，E11 配缓慢呼吸 |
| C1 | E03 开心露齿、E08 惊喜 | 直接取对应笑眼、上齿弧和惊喜圆口 |
| C2 | closed / parted / A / I / U / E / O / E03 / E08 | 九个独立槽。情绪锚点继续来自 C1。无音素的有声输入默认用 parted |

切片工具对照签选清单的相对路径、尺寸和 SHA-256，按各格眼角、眉位、唇缝局部取样。眉片避让发束，眼口受原保护区约束，保留母版 Alpha。合成面按层序一次生成，仅在面部脏时恢复 384 × 256 局部。闭眼底皮在 H6 内存中按配准曲线补平。闭合时撤去精绘眼片。E04 以移动睑缘遮挡固定虹膜，第 16 至 26 帧两侧仍露出的瞳孔中心须与中性逐字节相同。微笑叠加自然眨眼时，闭合量达到 5% 后比较同相位自然轨。打断发生的当帧撤口型并维持眼神，拒收迟到的能量，随后用 680 ms 回落。减少动态偏好优先。

## 私有复验

在 macOS 14 以上、Metal、Swift、pkg-config 和 libpng 环境从仓库根运行。所有输出使用仓外私有路径。AVATAR 和 PIN 指向 H01 冻结包和独立公钥，MASTER 为 A00002 原件。OVERLAY、CANDIDATE 分别是三板和四板包，各自带同名 .sig，H6PIN 单独保管。默认省略 --v2 即可复验旧路径。

```sh
umask 077
H="$PWD/spikes/avatar-h/h6"
bash "$H/build.sh" "$BIN"
bash "$H/atlas/build.sh" "$BIN"
"$BIN/H6" "$AVATAR" "$PIN" "$MASTER" "$V1_AUDIT"
"$BIN/H6" "$AVATAR" "$PIN" --v2 "$OVERLAY" "$H6PIN" "$MASTER" "$AUDIT"
"$BIN/H6Atlas" "$AVATAR" "$PIN" --proof "$OVERLAY" "$H6PIN" "$PROOF"
"$BIN/H6Atlas" "$AVATAR" "$PIN" --proof "$CANDIDATE" "$H6PIN" "$SPEECH_PROOF"
"$BIN/H6Atlas" "$AVATAR" "$PIN" "$OVERLAY" "$CANDIDATE" "$H6PIN"
"$BIN/H6Atlas" "$AVATAR" "$PIN"
"$BIN/H6" "$AVATAR" "$PIN" --v2 "$OVERLAY" "$H6PIN"
```

签发仅限拥有对应 Secure Enclave 密钥的私有构建机。工具不生成或导出明文私钥。LIST 指向选稿清单，VAULT 指向本机受保护的密钥表示。输出路径必须尚不存在，目录权限 0700。先独立核对选稿摘要，变更任何一格都须复验配准。

```sh
"$BIN/H6Atlas" "$AVATAR" "$PIN" --pack "$MASTER" "$LIST" "$OVERLAY" "$VAULT"
"$BIN/H6Atlas" "$AVATAR" "$PIN" --speech "$MASTER" "$LIST" "$CANDIDATE" "$VAULT"
```

左右键选段，单击下一段，空格暂停，回车定格，A 恢复轮播，S 切换大小，Esc 退出。离线验收按 60 Hz 驱动，检查 E01 对原画零差异、十二个不同的终点、受保护像素、Alpha、原尺寸及 180、300、360、600、720 px 宽的终点。另测每个表情的自然闭合、双眼视线边界、红晕半强度、60 次交替打断及候选九口型去重。需要人工查看原生、4× 局部、桌面尺寸与动态中间态。

## 显存

四页均以原生精度紧排，复制 2 px 边缘，单页不超过 512²。预留槽固定 96 × 45 px。初次合成完成后检测静态层弱引用清空才上传图集，避免新旧全套常驻。计入工作面、网格、纹理、对齐和在途资源。稳态上限 17.5 MiB，切页上限 19 MiB，硬限 24 MiB。宿主 drawable、驱动缓存和 CPU 内存另列，离线读回独立受 24 MiB 限制。

真图切页试验在预览队列静止时逐页执行取消与发布，计入新页、旧页和整页暂存，行按 256 B 对齐，暂存按 16 KiB 上取整。完成前及回收前均拒绝第二次切换。验证 GPU 字节、未更换页与弱引用释放。无额外参数的 H6Atlas 另跑合成满载数据，两种预算分别报告。

## 工程与上屏双层门禁

```sh
(cd "$RUN" && "$BIN/H6" "$AVATAR" "$PIN" --v2 "$OVERLAY" "$H6PIN" --soak)
python3 "$H/measure.py" "$RUN/h6-events.csv" --soak
python3 "$H/measure.py" "$RUN/h6-events.csv" --soak --physical
xcrun swiftc -swift-version 5 -O "$H/probes/Presentation.swift" -o "$BIN/probe"
"$BIN/probe"
"$BIN/probe" --transparent
(cd "$H" && python3 -B -m unittest test_measure.py)
python3 -B "$H/lid_check.py" "$V1_AUDIT"
```

使用空 RUN 目录。--probe 短测约 12 秒，含 40 次可见期间同尺寸失效、缩放、隐藏恢复和连续运动，可预填 stdout/stderr 管道，退出后才读取。--soak 测 1800 秒，第 4 至 6 秒请求隐藏，第 10 至 70 秒连续运动。另记进程起止、RSS 与退出清理。vmmap 与 footprint 在独立短测执行，避免暂停长测进程。lid_check 依赖 Pillow，限 v1 固定褶皱带回归。

CAMetalDisplayLink 在回调中交付 drawable 和 targetTimestamp，渲染队列只保留当前代次的最新请求。隐藏时暂停，恢复后强制重绘。最后一次代次核对、登记处理器、提交和采集提交返回时间与失效操作互斥。取帧、编码和等待 GPU 都在锁外。串行渲染队列按最新时刻推进，连续运动前预热一次积分时钟。单在途命令结束后才复用顶点流。静止时记录 hold，跳过合成与重复提交。独立队列批写数字事件，丢记录则进程失败。stages 记录命令准备起止与编码结束。旧 CADisplayLink 记录的准备段还包含 nextDrawable。仅实际隐藏再恢复分开统计，可见期间的代次切换仍计间隔。

1. 工程门禁按本次 CAMetalDisplayLink.Update 的 targetTimestamp 核对 addCompletedHandler 入口时间。按时率至少 99.9%，busy、不可用和无法解释的漏提计入分母。动态提交 P99 不超过 18 ms，超过 100 ms 的动态提交间隔为零。错误代次、隐藏提交、未知漏提、缺记录、连续运动误保持均阻断。结合实际进程退出码判断。
2. 物理门禁只认 addPresentedHandler 返回的非零 presentedTime。--physical 同时要求工程和物理通过。全零单列 no-timestamps，在有可观测时间的显示器或获授权的实机录屏上另验。禁止使用提交、GPU 完成、回调时刻或插值代替。最小探针只画纯色，比较透明和不透明悬浮窗、直接呈现和最短呈现时长。

另列 callbackBudgetRate，按显示回调到完成处理器是否在 1/60 秒内计算，同样将忙碌和不可用计入分母。callbackBudgetPassed 还要求通过提交间隔、代次与完整性检查。若显示目标在回调到达前已过期，expiredOnArrival 计数，原始目标仍算未命中。固定帧预算不覆盖原始门禁退出码，也不推算上屏。

历史 RSS 末段未解释的 1.97 MiB 按项目裁决关闭。此前分阶段卸载回收约 9.20 MiB，末段中位数 34.13 MiB 且趋稳。旧进程无可追溯分页快照。新签名包的资源实测单列。
