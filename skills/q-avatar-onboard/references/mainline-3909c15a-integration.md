# Q 版宿主接入（基线 3909c15a）

基线为 3909c15a31c17eacbf833372ac6f2ad48d85de0b。原生入口为 `AETHERIA_BUILD_SIDE_DOCK=1 bash spikes/avatar/native/build.sh "$OUT"`。实际组装由同目录 release.py 使用 --output、--cache、--python 和 --test-avatar-key 调用它。metallib.py 预编译 Audit.metallib，编译器注入 AETHERIA_AUDIT_SHA256。release.audit 检查构建记录和资源，成品采用本机 ad-hoc 签名。Atlas 纹理由 StagePool 控制，沿用匿名 mmap 快照和释放机制，不预分配固定堆。

主线的 `Window.mm` 已原生支持 `FLOATMT1` 静息合帧。`floatRest` 只合并无插片的中性静息帧，眨眼、输入、语音、动作、邀请和反馈仍按原时钟处理。`DesktopDockBridge.mm` 已内置侧栏槽位审计。设置 `AETHERIA_Q_AUDIT=1` 时，侧栏呈现后会记录双姿态状态和实际加载的表情槽数。

体验版直接从干净的仓库根目录构建，无需仓外克隆或派生补丁。组装时若已有发布记录的提交与当前 `HEAD` 不同，则重新构建。验收时核对应用包内 `Contents/Resources/build.json` 的 `commit` 与当前 `HEAD` 完全一致，并校验 `Audit.metallib` 摘要和应用签名。

## 画面和交互

StageMenu.inc 维护外观菜单。签名包先经 --check-avatar 子进程校验，选择后切换已验签的舞台快照。鼠标视线与部位触碰沿用 Window.mm，Option、Shift、Command 分别触发甜点、捧书、漫步。切换舞台外观不会改变聊天对象。侧栏图片在启动时绑定，需要切换配套侧栏时使用相应角色的启动器。

Desktop.mm、DesktopDockBridge.mm、DockNativeVoiceInputService.mm、Audio.mm 和 VoiceInput.mm 联编，运行时设置 AETHERIA_ENABLE_SIDE_DOCK=1。以 -avatarImage 指定 perch.png，-expandedAvatarImage 指定 rest.png，-expressionDir 指定同目录。另有 perch-{happy,blink,curious} 和 rest-{happy,blink,listening,thinking} 七张 PNG。审计在父目录保留两份兼容名称基图，表情目录必须加载 7/7。PerchAvatarLayer 按 512 上限缩略解码。侧栏有栖居、轻语与对话，沿用 ⌥V 中文口述、朗读口型、星匣、拖拽投喂、专注和 650 ms 邀请回执。默认离线启动不请求麦克风或录屏授权。语音、在线对话及人工交互须分项报告，不能从资源采样推断通过。

## 验收

使用空的私有目录预置角色和会话，host.sock 绝对路径不超过 103 个 UTF-8 字节。先验签双包和目录项，再启动带受管侧栏的 App。预热 22 秒，随后每 5 秒采样，共 37 个时间点，跨度至少 180 秒。dock_sample.c 读取物理占用与进程累计 CPU 时间，按 Mach 时间基换算。逐进程生命周期峰值 ≤ 500 MiB，Desktop 采样峰值 ≤ 300 MiB，StagePool 峰值 ≤ 24 MiB，Desktop、Host、Core 合计单核 CPU < 1.2%。要求进程身份一致、可见透明、帧号增长、侧栏基图和七槽实际加载。stop 后检查三个 PID 和套接字消失。overview.png 取自原生 Metal 回读，侧栏审计图取自原生预览，不读取真实桌面。
