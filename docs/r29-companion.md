# R29 栖光隔离陪伴候选

工作树继承 R28 58bc12bfabd93afb0b5d4ed40d0e77125914cf92。原生文件取自 R24 aa2f46b42965fb934547f4d0a25ac56247888a0c。沿用该版本的 PetPanel 提取、私有直连、透明 Metal 表面和像素桥。独立短窗结束后自动退出。正式组合 QIGUANG-C03-R09-FULL-BODY-D36 保持原样。关闭候选即可回到原工作树和启动器。DeepSeek P0，H01 独立，OD-010、011、012、015 开放。

## 复跑

MAIN 指向主项目 7e90263e817e207587c17990b7ba613963cd623f 的只读导出。沿用 R28 环境与私有输入，OUT 是新建空目录。不得复用真实用户数据库。只在独立测试进程导入 fixture，它在进程内暂时替换 Core 的 MockAdapter 工厂，退出时恢复。需要 macOS、已安装的 Chrome 和 Xcode、psutil、orjson、R28 的本机依赖及构建 R24 时的 AETHERIA_SOURCE 历史。

```zsh
export PYTHONPATH="$MAIN:$PWD:$PYTHONPATH" PYTHONDONTWRITEBYTECODE=1
input=("${assets[@]:0:6}" "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN")
bash adapters/native/build.sh "$OUT/build"
python3 -m adapters.native.launch "${input[@]}" "$OUT/build/R29" "$OUT/mixed" mixed --window-stream
python3 -m adapters.native.launch "${input[@]}" "$OUT/build/R29" "$OUT/control" control
R29_EVENTS="$OUT/mixed/events.jsonl" python3 -m adapters.native.pairs "${assets[@]}" "$OUT/pairs"
python3 scripts/local_checks.py --output-parent "$OUT/checks"
```

## 契约

- fixture.py 以 Store(":memory:") 和项目的 new_conversation 建立测试身份。Core.command 真实提交和取消。只在模拟适配器延时返回固定 delta、terminal。按帧读取 workshop_state 和 get，核验 workshop_validate。相同 command_id 与状态只转发一次。成功接受 Think 的帧在收到原生提交确认后回传 workshop_receipt 到 visual_committed。退出调用 workshop_retire。未启用正式 Host、聊天界面、网络、人格或长期记忆。
- r29_events.Binding 只接收受信调用方核验后的投影。character_id、conversation_id、surface_id 为绑定，operation 为请求。夹具每次绑定或新提交递增 presentation generation，禁止反向重放。published 是同一 Python 进程投影时的 monotonic_ns。相同请求按阶段去重，撤销、隐藏或方向接管后拒收旧回调。语音回调另核对 operation、generation、playback 和递增的位置。R28 的 LOCO generation、ticket、serial 仍由原协调器管理。
- 队列只表示提交，运行时等待触发 Think。文本增量的 speaking 只结束等待。终态完成且匹配固定音频时才准备播放。唯一音源属于 driver.mjs 的本地夹具。AudioContext 运行且越过排定起点后进入 Speech。按同一 PCM 的 R28 envelope 插值，暂停不推进，恢复用原时钟。尾部进入 SpeakingExit，结束以 done 收口。停止、换角、撤权或故障关闭音源。问候与文字注意是单独的合成事件，没有麦克风。手工 Timeline 沿用独立入口。
- mixed 保存自身窗口的 SCStream 合成样本，标记带编码序号。control 仅采三档自身窗口，触发取消、失败、连续提交、静默、音频缺失、隐藏、换角、方向、停止、撤权。WebKit performance.now 使用毫秒，原生 CACurrentMediaTime 和 Metal GPU 时间为秒，poseAt 是 Python perf_counter 毫秒。sync 给出相对 WebKit 的两组七次探测偏移区间。按帧身份配对，SCStream ticks 仅在其自身时间域用 numer/denom 换算。浮点配对另用 Chrome Metal 重放所采正面通道，不能替代原生呈现证据。
- 正式接入仍需宿主授权、跨进程代次与失效通知、正式播放器和安全的 PCM 或口型时钟输入、实际交互验收及回退。不得将测试音源和生产播放器同时启用。
