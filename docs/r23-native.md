# R23 隔离候选

基于 f5266297bbce1ac00b2ced6bd7e02b5928558390。日常入口仍为 QIGUANG-C03-R09-FULL-BODY-D36。构建方式、九个私有输入、受控窗口采集和进程归属限制沿用 [R22](r22-native.md)，输出二进制为 R23。保持 D36 冷启动。以下从工作树根目录执行，每次使用新的私有输出目录。

```zsh
bash adapters/native/build.sh "$O/build"
function run_r23_candidate() {
  local label=$1
  shift
  caffeinate -i python3 -m adapters.native.launch "${input[@]}" "$O/build/R23" "$O/$label" --fast --collect "$@"
}
for transport in serial async binary; do
  run_r23_candidate "$transport" mixed --pixels "$transport" --seconds 40
  run_r23_candidate "$transport-pairs" pairs --pixels "$transport" --reference "$E19/verified/full"
  python3 -m adapters.native.compare "${input[@]}" "$E19/verified/full" "$O/$transport-pairs" "$PREV"
  run_r23_candidate "$transport-control" control --pixels "$transport"
  python3 -m adapters.native.window_check "$O/$transport-control"
done
run_r23_candidate history history --seconds 600 --reference "$E19/verified/full" --frozen "$PREV"
for mode in pressure fault exitTest disconnect; do
  run_r23_candidate "$mode" "$mode" --pose direct
done
run_r23_candidate direct mixed --pose direct --seconds 40
run_r23_candidate paced mixed --pose direct --budget 22 --seconds 40
run_r23_candidate observe observe --width 186 --pose direct --budget 22 --seconds 12
python3 -m adapters.native.window_check "$O/observe"
run_r23_candidate resident mixed --pose direct --budget 22 --seconds 1801 --plan adapters/native/native-plan.json
python3 -m adapters.native.analysis "$O/resident"
xcrun clang++ -std=c++17 -fobjc-arc -O2 -framework AppKit -framework Metal -framework QuartzCore adapters/native/Probe.mm -o "$O/probe"
"$O/probe" > "$O/probe.log"
```

## 契约

- 运动服务每次只有一次求值，时间始终取实际 performance.now。canvasAck 仅用于拒绝旧绘制。原生模式只把收到同一窗口会话、命令 epoch、generation 和 sequence 的 commit 回执交给 Lease。LOCO 内部 presented 事件仅指运动状态机所需的提交。转身末帧由服务端从原计划的 ended 标志标出。命令、事件、模式或代际变化、暂停和 Idle 都等待提交。失败或超时清屏退出。普通帧允许一个在途和一个可替换待发帧。取消保留之前确实提交的凭据供 Lease 核对，迟到回执不能改写它。
- serial 保留串行等待和主线程转换作为插桩对照。async 在后台解码 Base64。binary 将同源 RGBA 交给带租约的单槽暂存区，用一次性票据和完整帧身份经继承的 socketpair 取回。direct 姿态通道从 WKScriptMessage 走同一个私有描述符，使用原 Lease、原编码器及独立 HTTP 校时。禁止在输出记录中写入租约和原始消息。默认 async、HTTP、无提交等待。禁止混用两个控制器。
- 图层和窗口操作由主线程管理。工作队列完成预乘、drawable 获取和编码，主线程在提交前复核当前图层、窗口、会话、代际和递增序号。三个上传槽只在 GPU 完成回调后复用。budget 表示以计划帧起点为基准的提交目标毫秒数，已迟到则立即提交。独立记录准备、等待、提交及端到端年龄。计时段不采集窗口。日志异步串行写出，积压超过 1024 条时中止验收。
- 客户端给服务及 AppKit 分别校时，取七次探测中最窄的区间，两端各加 1 ms。每 30 秒异步更新。阶段时长优先使用同一时钟，单向估计随附偏移半宽。WebGL flush、画布 drawImage 返回、getImageData 完成、像素接收、Metal commit、GPU 完成、窗口散列匹配分别记录。回调内 presentedTime 为零时不给物理呈现计时结论。见 Apple 的 [drawable 时间](https://developer.apple.com/documentation/metal/mtldrawable/presentedtime)、[drawable 获取](https://developer.apple.com/documentation/quartzcore/cametallayer/nextdrawable())和[消息类型](https://developer.apple.com/documentation/webkit/wkscriptmessage/body)。
- history 按顺序把所有浮点图层和最终结果与本机 R21 压缩档案解压值逐字节比较。验收另核 history.jsonl 共 1642 项且 same 全真。pairs 还会把画布送入实际像素通道并记 BGRA 散列。压力测试故意延迟回执或提交，单独检查被替换帧、退休、稳定提交和释放。精确物理呈现、真实 2×、长期性能及生产接入分别判定。

## 诊断写入与退休交叉

首轮长测在每 100 条传输记录后由请求线程写出。改为有界后台写入，最多积压 16 批，退出时收尾并核对完整性。队满或写入失败会使验收失败。直连姿态另记 AppKit 入口、IO 队列开始、交换返回和主线程回复四个时间。若普通帧在屏障前已提交，之后才收到退休回执，分析器单独保留原生提交和 GPU 完成；核对退休事件、同一次尝试和屏障时间，禁止用该迟到回执确认 LOCO。关键帧、缺回执和屏障后提交不适用这项归类。
