# 受管桌面侧栏

普通构建保留快捷聊天。要试用侧栏，在桌面构建前设置 `AETHERIA_BUILD_SIDE_DOCK=1`，启动时再设置 `AETHERIA_ENABLE_SIDE_DOCK=1`。沿用桌宠本身的启动参数和本机受管服务。未绑定时先在快捷聊天选择角色与会话。菜单中的“本次切回快捷聊天”关闭侧栏和在途请求，保留同一套 Core 数据。下次启动取消运行开关即可。会话草稿只保存在本次侧栏实例中。

- 侧栏只使用现有私有套接字 RPC。舞台继续由桌面原有通道独占发布。切会话先撤销在途操作，序列化发送、取消和绑定。失去绑定时撤下侧栏，清空当前视图与缓存。
- 星匣每次按关键词向 Core 取最多四页，每页五项。Core 未提供原消息位置时只在星象里预览，不构造跳转。关闭星匣会使旧查询失效。
- 邀请沿用原有资格和显示凭证。只有短固定邀请进入侧栏，涉及模型生成、照护或跟进的内容保留原有说明和控制。侧栏本地预览不计入 Core 回执。
- 拖拽沿用标签和有限文本预览，发送时随提示交给原会话。不会重开文件、上传图片原件或访问链接。临时对话与语音输入使用本机模拟，未接入麦克风。
- 立绘沿用侧栏的 `-avatarImage`、`-expandedAvatarImage`、`-expressionDir`。其余交互和音景使用原有侧栏设置。

## 本地回归

在仓库根目录运行。使用独立签名的本机测试外观、独立公钥和全新仓外输出目录。可同时启用 H 场景构建，并向验证脚本追加 `--scene "$RESOURCES"`。默认构建不包含验证入口。

```sh
bash spikes/avatar/side-dock/build.sh --test
AETHERIA_BUILD_SIDE_DOCK=1 bash spikes/avatar-h/native/build.sh "$OUT" "$PIN" -DPET_INSTRUMENTATION
python3 -B spikes/avatar/native/verify_dock.py "$OUT/Aetheria" "$SIGNED_BASE" "$EVIDENCE"
```

验证脚本使用合成九槽、隔离数据库及受管 Host 的模拟适配器。对话和搭话结束后，静置 22 秒，再连续观测 180 秒，每 5 秒采样。Desktop、Host、Core 分栏报告 phys_footprint 和进程生命周期峰值，逐进程上限 500 MiB。三进程合计静息 CPU 小于单核的 1.5%。纹理池上限仍为 24 MiB。最后核对退出、套接字与三个进程清理。
