# R22 隔离 AppKit 候选

R21 冻结点为 dc4aed80279d2ba773c8774e560d9d84bb7ea24d。正式产品继续使用 QIGUANG-C03-R09-FULL-BODY-D36。独立候选只消费当前 C03、已登记九层、studio.surface/20.1 和 studio.projection/21.1。普通输出为预乘 RGBA。无损直通原画导出仍走原画链路。

## 接入

构建脚本从主项目 9012342ac85a62c9d6b0c02e0e21a0ec35036fd0 提取 PetPanel 和 Geometry.hpp。保留非激活面板、可见工作区定位、拖动、点击和菜单。只加载表现窗口，未链接日常 Host、Core、配置、聊天、身份或记忆。AppKit 只发用户动作和可见性命令。表现租约沿用 R20 Lease、R13 TurnSession、R21 Model 和 D36 上身与步态适配器。一个时间戳驱动根、相机、头、身体和接触脚。D36 右行使用登记的 90° 侧面绑定。

主文档通过标准输入取得的一次进程级随机秘密访问临时 loopback 服务。WebKit 使用非持久会话。资源只对同源会话开放，服务端只保留一个有效租约。主文档及 WebView 实例均校验后才允许提交。旧请求按命令代次、本次窗口代次及动作包 generation/sequence 拒绝。撤权立即清屏。失去上下文或内容进程时拆除旧视图和图层，交互入口最多尝试一次全新装载，失败退出。计时验收遇到失效直接中止，禁止拼接时长。

本机直接展示 WKWebView 会出现白底。候选使用公共 API 读取最终 2D 画布 RGBA8，通过消息桥串行发至 AppKit，转换为预乘 BGRA8 后由 Metal 拷贝到透明 CAMetalLayer。至多三个上传缓冲，窗口隐藏时移除图层。Metal 不参与姿态求值、网格和材质着色。浮点等价验收在量化和画布拷贝之前进行。窗口合成验收独立进行。

## 本机复跑

需要 macOS 14.4 以上、Xcode 工具链、主项目源码、本机 Chrome 和 R21 同一套私有输入。额外使用 psutil、zstandard，可选 orjson。以下从 R22 工程根目录用 zsh 运行，每组使用新的私有输出路径。启动脚本不安装应用、不改默认启动器。R21 资产变量和注册路径沿用前轮。

```zsh
export O=${SSD1}/U-AETHERIA-Avatar-Studio-R22
source "$O/env"
bash adapters/native/build.sh "$O/build"
function run_r22_candidate() {
  local label=$1
  shift
  caffeinate -i python3 -m adapters.native.launch "${input[@]}" "$O/build/R22" "$O/$label" "$@"
}
run_r22_candidate manual live --width 186
run_r22_candidate check control
python3 -m adapters.native.window_check "$O/check"
run_r22_candidate loss fault --width 186
run_r22_candidate screen observe --width 186 --seconds 10
python3 -m adapters.native.window_check "$O/screen"
run_r22_candidate pixels pairs --reference "$E19/verified/full" --fast
python3 -m adapters.native.compare "${input[@]}" "$E19/verified/full" "$O/pixels" ${SSD1}/U-AETHERIA-Avatar-Studio-R21/final
run_r22_candidate long mixed --seconds 1801 --plan adapters/native/native-plan.json --fast --collect
python3 -m adapters.native.analysis "$O/long"
```

手动入口点按转身续播，右键菜单支持回正、暂停、恢复、Stop 和退出。验收入口无需交互。仅 probe、observe、control 和 fault 会采集本进程的指定窗口。只使用 SCShareableContent.currentProcess 和单窗口过滤器，关闭光标与子窗口。若系统无法提供本进程窗口，则留缺证。禁止改为屏幕区域抓取。

复跑原冻结基线时，从干净的 R21 同提交独立检出启动，使用 R22 的 base.py 绝对路径。先用 swiftc 编译 thermal.swift 至 "$O/thermal"。对该检出加载相同资产环境，运行 caffeinate -i python3 "$R22/adapters/native/base.py" new-baseline "${input[@]}"。plan.json 固定主段、短测、暂停及隐藏时间。分析程序按帧开始时的状态积分，包含最后一帧至测量结束的时段。动作占用秒数不代表每一毫秒有新像素。

## 时间和证据

mixed 代表双向转身接续，sweep 是连续角度采样。--chrome 选择同协议的 Chrome 探针，--close 禁用 HTTP 连接复用，--warm 使用独立临时租约预热，--fast 启用可选的快速序列化，--collect 在服务启动前执行一次 Python 循环垃圾回收。默认不预热。原始跟踪逐批落盘，GPU 在途上限 12，服务写入缓冲上限 128，慢回收记录保留最后 4096 条。专用计时入口单次运行后退出。

客户端时间为 performance.now 毫秒，服务端为 monotonic_ns 转毫秒。每 30 秒用七次探测里最窄的区间估算服务端减客户端的偏移。区间两端各加 1 毫秒量化余量。单向估算含调度和协议栈开销，另报双向残差及分段局部差值。响应到达按 headers、读完正文、JSON.parse 分开记。完成观察含轮询等待，WebGL 栅栏和 Metal 命令完成均不代表显示。AppKit 时序单独用 CACurrentMediaTime。只有非零 presentedTime 可计入 drawable 呈现时间。连续抓帧用最终预乘像素散列关联采样前 250 毫秒内的提交，保留全部重复姿态候选。无法将样本间隔外推成物理屏幕帧率。

OS 采样区分 CPU 累计秒数、RSS、文件描述符和整机可用内存。CPU 百分比按相邻采样计算，100% 代表一核。WebKit 的 XPC 进程由 launchd 管理，仅按启动及退出窗口相关性登记，不依据名称杀进程。逻辑纹理登记不等同于驱动、统一内存或 RSS。完整证据及私有素材留在 SSD1。
