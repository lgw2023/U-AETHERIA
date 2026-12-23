# 受管桌面侧栏

[Finder 伴侣候选版](../../avatar-h/native/SceneSlot.md)自动发现同级立绘，菜单选择会在下次启动时恢复。下述开关适用于开发宿主。

普通构建保留快捷聊天。要试用侧栏，在桌面构建前设置 `AETHERIA_BUILD_SIDE_DOCK=1`，启动时再设置 `AETHERIA_ENABLE_SIDE_DOCK=1`。沿用桌宠本身的启动参数和本机受管服务。未绑定时先在快捷聊天选择角色与会话。菜单中的“本次切回快捷聊天”关闭侧栏和在途请求，保留同一套 Core 数据。下次启动取消运行开关即可。会话草稿只保存在本次侧栏实例中。

- 侧栏只使用现有私有套接字 RPC。舞台继续由桌面原有通道独占发布。切会话先撤销在途操作，序列化发送、取消和绑定。失去绑定时撤下侧栏，清空当前视图与缓存。
- 星匣每次按关键词向 Core 取最多四页，每页五项。Core 未提供原消息位置时只在星象里预览，不构造跳转。关闭星匣会使旧查询失效。
- 邀请沿用原有资格和显示凭证。只有短固定邀请进入侧栏，涉及模型生成、照护或跟进的内容保留原有说明和控制。侧栏本地预览不计入 Core 回执。
- 拖拽沿用标签和有限文本预览，发送时随提示交给原会话。不会重开文件、上传图片原件或访问链接。临时对话使用独立的本机模拟服务。
- 立绘沿用侧栏的 `-avatarImage`、`-expandedAvatarImage`、`-expressionDir`。其余交互和音景使用原有侧栏设置。

## 口述和朗读

用 ⌥V 或麦克风按钮开始口述，回车或再按一次 ⌥V 结束采集。最终结果只写入草稿，Esc 丢弃本次口述。应用包需要麦克风和语音识别用途说明、已有的两项系统授权、可用麦克风和本机中文识别支持。缺少条件时，侧栏显示原因，不请求权限，不转到云端。裸可执行文件没有用途说明，不能用来做真麦验收。

「声音」中的「朗读回复」默认关闭。开启后只在当前操作收到完整助手回复时调用本机中文 AVSpeech。提交、⌘.、切换会话、收起、撤权、切回快捷聊天或开始语音输入会停止朗读。口述前等待音频引擎给出的剩余排空时间。侧栏没有云端朗读入口。

## 本地回归

在仓库根目录运行。使用独立签名的本机测试外观、独立公钥和全新仓外输出目录。可同时启用 H 场景构建，并向验证脚本追加 `--scene "$RESOURCES"`。默认构建不包含验证入口。

```sh
bash spikes/avatar/side-dock/build.sh --test
AETHERIA_BUILD_SIDE_DOCK=1 bash spikes/avatar-h/native/build.sh "$OUT" "$PIN" -DPET_INSTRUMENTATION
python3 -B spikes/avatar/native/verify_dock.py "$OUT/Aetheria" "$SIGNED_BASE" "$EVIDENCE"
```

自动化用 `NATIVE_EXERCISE=dock` 选择模拟口述和离线音频图，使用已安装的本机中文语音。运行 `bash spikes/avatar/native/voice_tests.sh` 可单独验证注入的授权、采集、最终回调、取消和残音等待。两者都不申请麦克风或语音识别授权。

验证脚本使用合成九槽、隔离数据库及受管 Host 的模拟适配器。对话和搭话结束后，静置 22 秒，再连续观测 180 秒，每 5 秒采样。Desktop、Host、Core 分栏报告 phys_footprint 和进程生命周期峰值，逐进程上限 500 MiB。三进程合计静息 CPU 小于单核的 1.5%。纹理池上限仍为 24 MiB。最后核对退出、套接字与三个进程清理。

## 专注、表情与在线回归

开启专注后，完整栖光场景进入坐读。收起输入面板且连续静息约 50 秒后翻页。展开输入、对话、减少动态和休眠会暂停计时。提前结束回站，自然完成时伸展后回站。C03 和 FLOAT 只在空闲时接收本机动作。半身与基础姿态包保留原有表现。

侧栏只读舞台已接纳的表情与记忆脉冲。星象图给每条已审核角色记忆保留一个星点。卡片中的模型说明当前文字服务，不能用作历史记忆的生成来源。菜单里的「文字服务设置」沿用快捷聊天的核准流程。未核准、配置变更、缺凭据和额度耗尽时停止发送。

在仓库根运行以下专项。需要本机 Node、已有的锁定文字运行时依赖、独立签名的 H 基座与场景资源。每次指定新的仓外目录。桌面保持可见，系统减少动态关闭。脚本只向 IPv4 回环夹具发送合成内容，不继承登录会话的凭据。

```sh
AETHERIA_BUILD_SIDE_DOCK=1 AETHERIA_BUILD_H_SCENES=1 bash spikes/avatar-h/native/build.sh "$OUT" "$PIN" -DPET_INSTRUMENTATION
python3 -B spikes/avatar/native/verify_dock_live.py "$OUT/Aetheria" "$SIGNED_BASE" "$LIVE_EVIDENCE" --scene "$RESOURCES"
xcrun clang++ -std=c++20 -fobjc-arc -Wall -Werror -DAETHERIA_SIDE_DOCK -framework Foundation spikes/avatar-studio/adapters/metal/HostTests.mm -o "$OUT/HostTests"
"$OUT/HostTests"
```

夹具先验证缺凭据拒绝，再对同一回环接收方审核并启用合成凭据。实际发出三次请求，分别用于分片标签、快捷键取消和流中停用。启动前仅预置合成历史、初始记忆和待审候选。打开星象图后由运行中的 Core 审核候选。专注计时使用真实时钟，62 秒用例覆盖一次自动翻页和自然完成。
