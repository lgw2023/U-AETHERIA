# 栖光 C03 R31 本机候选

从 Studio 7a2278f 与 Host 76a6988 继承。构建依赖 Host 232147cb838a18d068ffb6fd4acf0fe1c11bc7fe，tree 08942fbf56e59218de70e3038c40182f578c9ecb。使用 R30 的九项输入、Python 环境和四个资产变量，运行 python3 -m adapters.native.bundle "$OUT" "$H" "${input[@]}"。应用内嵌两树运行代码，私有资产留在 SSD1。签名仅供本机使用。

双击打开快捷聊天。菜单栏「栖光 R31」提供暂停、继续、停止、隐藏、归档及退出。空白窗口表示没有显示权。归档恢复后须选择有效会话或提交新请求，已撤销的历史内容不复播。没有真实模型、TTS 或麦克风。默认无采集。命令行追加 normal、window、views、dialogue，依次启用时间记录、自有窗口、快捷聊天内容和音频旁路。interrupt、scope、lifecycle 分别验证语音、租约、异常。每次启动单独创建资料目录。

## 边界

- c03.json 登记 325 项输入的实际字节摘要，映射 C03/front/R09-D36。启动先核对摘要，再创建模型。只给 mock offline-dialogue 的测试角色写入独立登记。窗口保持透明，pending 仅允许无动作的隐藏预览。Metal 提交回执匹配后才能调用 outfit_frame，再经 inspect、watch 和带 outfit_scope 的 Workshop 取得授权。该首帧是原生提交证据，窗口匹配另计。
- 单线程后台轮询，只有一个在途投影。锁内验证，姿态线程只消费完成的结果，命令时效仍受 Core 限制。本地 500 ms 失联保护、过期、换绑或撤权均停止展示，竞争失败不抢回。只有已有提交证据的 Think 等待动作回报 visual_committed。文字开始时等待完成，取消时中断，丢失提交凭证时走失败分支。失效命令只做本地退休。语义 speaking 和 idle 不签发语音许可。
- 语音由单个 Web Audio 所有者播放本地签配的固定回复。控制消息由原生菜单发出。正式媒体需要 Host 为已完成的操作签发短期播放权，绑定角色、会话、Core epoch、权限版本、选择票、renderer lease、command、operation、playback、generation 和音频摘要，核验单一持有人、首次起播和末次 PCM，支持取消、过期和重连后拒收旧回调。
- 采样只读本进程窗口。window.zlib 按小端序存放 uint32 序号、uint32 压缩长度、zlib 压缩的 564×728 BGRA。独立归档队列设上限，写入失败即验收失败。没有增加像素桥容量。
