# Avatar Studio · macOS 桌宠预览

从 Lab29 的独立 Studio 提取离线宿主、舞台及其动作依赖。基线为 d2da162cfd1bc7506f5e726fc6411fa9ce4ea905。渲染器、原生 AppKit 窗口和 WebKit 播放器共用本机角色包，无需工坊服务。这里只包含源码与合成测试。请自行使用可信、已获授权的 C03 格式 .avatar 文件。

在本目录运行以下命令。构建需要 Python 3、macOS SDK 和 Clang，测试使用 Node.js。

```sh
node --test tests/*.test.mjs
mkdir -p out
bash adapters/preview/build.sh "out/Avatar Preview.app" "$AVATAR_PACKAGE"
```

在 Finder 打开应用。拖动角色放置，轻点互动，悬停或右键打开工具条。「更多」提供换包、双屏对照和退出。「自主开」可以切换自动活动。双屏用于对照原版和修改版，支持单帧、调速及动作演示。

在空目录运行可执行文件，追加 `--verify` 检查姿态和覆盖，追加 `--live-check` 检查实时互动。用 `--observe 1803` 连续观察并输出逐秒 JSON，另行采集进程资源。测试窗口忽略真实鼠标，合成事件限应用内部。创建 frames 目录并追加 `--film` 可保存本应用内容快照。不要提交生成物、角色包或本机验收记录。
