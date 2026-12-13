# R24 私有姿态与显示证据

从 R23 的 b074a38053230e53e87af9dd3a303ad9f015f9d3 独立开发。正式入口保持 QIGUANG-C03-R09-FULL-BODY-D36。沿用 [R23 的九项输入、同源租约、动作确认、生命周期与历史检查](r23-native.md)，构建产物改名为 R24。工作区外使用 SSD1 的私有空目录。采集不需要桌面或权限变更。

## 复跑

以下从仓库根目录执行。input、E19 和 PREV 沿用 R23 的本机材料路径。每次使用新的 O。测试包括负例，服务启动时的预期 403、410、400、404 见 guard_checks。

```zsh
python3 scripts/local_checks.py --output-parent "$O/checkout"
bash adapters/native/build.sh "$O/build"
python3 -m adapters.native.socket_probe > "$O/socket.json"
bash adapters/native/display.sh "$O/link"
"$O/link" > "$O/link.jsonl"
python3 -m adapters.native.evidence24 "$O/link.jsonl"
function r24_candidate() {
  local name=$1
  shift
  caffeinate -i python3 -m adapters.native.launch "${input[@]}" "$O/build/R24" "$O/$name" --fast --collect --pixels async --pose direct --budget 22 "$@"
}
function r24_timed() {
  local label=$1 seconds=$2
  shift 2
  r24_candidate "$label" mixed --seconds "$seconds" --plan adapters/native/native-plan.json "$@"
  python3 -m adapters.native.analysis "$O/$label"
  python3 -m adapters.native.evidence24 "$O/$label" > "$O/$label-pose.json"
}
r24_timed A 40
r24_timed B 40 --response-buffer
r24_timed B2 120 --response-buffer
r24_timed A2 120
r24_timed off 20 --response-buffer
r24_timed marked 20 --response-buffer --window-stream
python3 -m adapters.native.evidence24 "$O/marked/events.jsonl"
```

R23 原预算按计划起点计时，迟到立即提交。只改变响应方向的两端缓冲，读取实际值，默认保持系统配置。配对检验先看 Turn 请求和本机交换尾部，再核对间隔、关键动作年龄、合并和缺失。只有可重复的实际端到端收益及回归通过才执行一次 r24_timed resident 1801 --response-buffer。对照与正式段都不启用采集。保留所有非计划异常，超过 100 ms 一次即未过严格门槛。

## 记录口径

- 请求仍为至多 4096 B 的换行分隔 JSON，无长度头。服务记录开始等待读、首次 peek 返回和读完换行的时刻。首批可能包含整行，等待读的时间包含帧间空闲。响应有网络序长度头和至多 256 KiB 的姿态数据。仅增大服务发送与客户端接收缓冲至 128 KiB。阻塞语义、单次在途、串行队列和认证不变。
- transport.jsonl 的前五列保留，末列直连细分为等待读、首批、编码开始、响应头起止、响应体起止、求值及编码含封装及头与体发送的线程 CPU 毫秒、线上字节。原 server 数组给出收齐、求值起止、编码结束及封装时刻。nativePose 为主线程入口、IO 开始、安排回复前及主线程实际执行。wire 为请求发送起止、头收齐、体读取起止、发送及等头及分配与读取的线程 CPU 毫秒、线上字节。received 为 WebKit 恢复。正文和密钥不记入诊断。
- 单向估计沿用七探测最窄偏移和 30 秒更新。跨服务与原生取两端半宽之和。微小负值保留，线程 CPU 不能区分所有阻塞与被抢占时间。收发过程重叠，禁止将阶段相加。criticalAgeEst 从动作对应请求创建算至原生提交，不能代替从实际点击到光学变化的时间。
- 独立 [CAMetalDisplayLink 回调](https://developer.apple.com/documentation/quartzcore/cametaldisplaylinkdelegate/metaldisplaylink(_:needsupdate:)) 使用 update.drawable，提交后等待调度，再直接调用 present()。两个 target 字段只作预测。屏幕证据单独使用 [SCStreamFrameInfo.displayTime](https://developer.apple.com/documentation/screencapturekit/scstreamframeinfo/displaytime) 的 mach ticks 差与 timebase 换算，仅解码当前进程指定窗口里的完整帧。无音频、鼠标、子窗口或桌面回退。左上 256×16 BGRA 像素由 8 位魔数、24 位序号和反码构成。仅在标记测试改写同一上传缓冲，普通候选不写标记。独立夹具及短时 mixed 均单窗口单会话，核对唯一序号及 GPU 完成。未匹配、无时间、重复、缺失和非完整状态独立登记。采样有成本，不能证明显示器逐帧扫描。
