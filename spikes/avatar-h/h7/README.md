# H7A 独立阅读预览

项目负责人已审定 03-ACDA、04-ABA、05-clearance、06-fingers，A/B/C/D 静帧按 S 级定稿。四稿三点超差与退出 2 作为只读档案。冻结 H01 身份和 H6 表情，阅读只替换下部衣身并叠合前臂、双手与书。仅实现 A/B，C/D 和右侧运动轨迹留槽。

## 构建和启动

在本目录操作。OUT、RUN、CUT 为仓外私有目录，CUT 和 RUN 事先不存在。依赖 Xcode、libpng、pkg-config，切片使用 Pillow、NumPy、OpenCV。H6 源码只读，build.sh 在 OUT 内产生专用预览副本，应用三份补丁以复用显示时钟、能量权重及 H6 编码器，并在验签的同一份快照中绑定 H6 摘要。签名包和默认基座都不写回。

```sh
bash build.sh "$OUT"
python3 -B -m unittest test_slice
python3 -B slice.py "$MASTER" "$INPUTS" "$CUT"
"$OUT/H7" "$BASE" "$ROOT" "$FACE" "$FACE_ROOT" "$BOOK" "$BOOK_ROOT" --sign "$CUT/payload" "$WRAPPED"
"$OUT/H7" "$BASE" "$ROOT" "$FACE" "$FACE_ROOT" "$BOOK" "$BOOK_ROOT" --audit "$RUN"
"$OUT/H7" "$BASE" "$ROOT" "$FACE" "$FACE_ROOT" "$BOOK" "$BOOK_ROOT"
```

INPUTS 包含定稿前景 fgA.png、fgB.png 和只补腰侧的 fill.png，全部校验摘要。签发只在已有匹配 Secure Enclave 受保护表示的构建机上运行一次。之后只需三个已签包、各自的公钥及 Metal 源文件。每个包的签名均为同路径追加 .sig。BASE 与 FACE 依次为 H01 v1.0 与 H6 结项包，BOOK 是独立 h-stage-v2/H7A 扩展。切片中按不同身体区域拆出互斥材质，手指覆盖处当前只保留可见面，移动到 C/D 前需使用已定稿露出面补齐遮挡。所有位置使用母版像素。

左右键选择日常、A、B 的 E01 至 E12。数字 1 至 9 依次给出 closed、parted、A、I、U、E、O、E03、E08，0 打断。空格暂停，A 自动轮播，S 改尺寸，Esc 关闭。使用合成能量事件，不开麦，不连接语音服务。A 与 B 在显示帧边界交接，连续折书、翻页、书签与呼唤事务留待后续阶段。

## 证据

- --audit 独占离屏读回，输出原尺寸图、360 个 60 Hz 呼吸样本与两次方向极值、12 表情、9 口型和 540×720 RGBA8 原速 60 fps 帧流。最后以同一 E01 对比日常基准。读回与窗口分开计费。
- 在空目录运行 --hot（75 秒）、--soak 或 --pipe（各 1800 秒，后者由外部测试夹具预填标准输出和错误管道）。长测连续热切换 120 秒，--hot 连续热切换 60 秒。--probe 只用于快速失效与缩放测试。用 ../h6/measure.py 解析 h7-events.csv，物理时间戳单列。switch 记录提交序号、目标态、稳态字节与累计峰值，release 记录拒绝次数、弱引用清空、峰值、基座初始化峰值。
- 日常无阅读页。A、B 各上传三个腰侧底片页及七个紧框件。每页含 2 px 复制边，采样限定在有效框。顶点、H6 合成面、旧态和新态纹理、最大上传页和 480 KiB 临时顶点缓冲预留共同准入，19.5 MiB 以内才可换载。共享内存直接上传，不重复分配上传缓冲。系统 drawable、驱动缓存、CPU 数据另列。新候选在串行后台队列预热，查验书本中心，完成后在显示队列按代次采纳。若前帧尚未完成，沿用同一代场景，最多借用一份独立顶点缓冲，GPU 完成前不复用。透明清屏并逐帧检查导出画布顶缘。失败保留旧态，弱引用未清空前不再分配。

用 `bash build.sh "$OUT" --tests` 额外构建 H7Tests，传入同一组六个包体和公钥路径。覆盖签名与发行者不符、17 次逐页缺失、超限 1 B、取消、迟到、释放、72 次换载逐帧 Metal 读回与最终 E01。运行 `python3 gate.py h7-events.csv --soak` 时，同步检查六条切换方向、至少 60 次发布、无拒绝、无未知或忙碌漏提、资源退账和 H6 原门禁。退出码还须结合进程本身的退出和清理结果判断。使用 `--hot` 的短测日志时省略分析器的 `--soak`。
