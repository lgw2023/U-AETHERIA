# H4 · 可选原生外观

[H3.1 驱动](h3-life.md) · [独立适配器](../../../spikes/avatar-h/native/) · [原生窗口](../../../spikes/avatar-studio/adapters/metal/Window.mm)

## 边界

默认原生构建不定义 `AETHERIA_OPTIONAL_SKIN`，无需 H 源码、Swift 对象、libpng、着色器、公钥或角色包。只有 H 目录下的独立脚本启用原生窗口的条件分支。运行时仍需显式指定 `AETHERIA_ENABLE_H_STAGE=1`。默认 DMG、Core、C03 资源池与打包器保持原样。

- H 构建从独立可信渠道固定 65 字节 X9.63 公钥。不得从待导入目录自动信任公钥。H 的选择入口只接受本机 `.avatar` 和同名 `.avatar.sig`，不更改主线 `ImportedStage.bundledata`、角色库、聊天绑定或服务配置。
- 后台加载仅接受普通文件，拒绝符号链接。主体上限 96 MiB，签名上限 128 字节。识别 `HSTAGE1\n` 后对同一字节快照执行 ECDSA P-256/SHA-256 验签、规范化清单与逐层校验、24 MiB 预算检查、真实网格中性试绘和 Alpha 检查。合成面计入 H 预算，宿主的显示双缓冲和系统 drawable 分开计。
- 主线程一次替换已验证的内存对象。每秒核对两份文件的设备、inode、长度和变更时间，发布前复查并用加载代次丢弃过期结果。外观来源消失或变动时先回到当前原生包，无原生包则隐藏角色并保持聊天。文件恢复后重新验签。菜单停用会撤销观察和待提交结果。原生菜单选其他角色也会停止 H 覆盖。本轮不持久化 H 的路径。
- 旧渲染代次、指针纹理及邀请见证在切换时失效。同一面板继续使用原生点击 Alpha 测试、拖动、大小、菜单和徽标。主线开发版的 `AETHERIA_PACKAGE` 仍是原有的本机开发输入，只能给可信、已校验的原生基线，不能把 H 包填到这里。

## 信号与回执

主线继续负责校验绑定、递增序号、命令、有效期、样式和邀请事件。适配器只读取已接受、未过期的快照，以及同一窗口的指针和音频输入。

| 输入 | H 处理 |
|---|---|
| idle、listening、thinking、speaking | 同名状态。settled 放缓呼吸幅度，engaged 微抬眉，fading 减弱倾角与眉部动作 |
| idle 且有有效邀请脉冲 | invite。用实际 H 微笑权重触发取样，等待命令完成和原生呈现或可验证重绘 |
| 通过像素命中与点击判定的 release 或 touch | 空闲时进入 touch，忙时叠加轻眨和弹簧冲量，保留认知状态及口型 |
| R-P9.3 音频和 #311 原生朗读 | 宿主从 AudioEngine.onPose 更新 desktop.mouthOpen，朗读中逐帧读取，限定在 0…1 送入 speechEnergy，显式 0、非有限值和断流静音帧立即闭口。Core 已静息时可以继续呈现说话，原认知包及租期保持不变 |

沿用主线「声音」菜单、朗读许可和焦点策略。H 不创建第二套音频引擎。仅在主线发出 speaking 且未启用本地朗读时使用 H3 的模拟包络。主线校验过的 turnExpression 在眉、嘴角和头部参数上体现，独立于语音开合。测试把本地合成 PCM 经过 R-P9.3 渲染时钟后逐帧送入同一适配器，不调用语音服务或麦克风。

沿用原生 publish 和 joinPulse，将同一合成纹理复制到 drawable 与邀请读回缓冲。DesktopReceipt 继续通过父进程 PID、私有管道、上一条快照、窗口锚点、像素摘要与呈现证据核对。心跳和离屏试绘均无权确认邀请。H 不新增 IPC、数据库访问或事件确认路径。

## 本机复验

在仓库根执行。D 是仓外绝对构建目录，PIN 是独立固定的 H 公钥，H 是完整 H3 签名包路径，C 是已校验的本机 C03 开发基线，E 是较短的仓外全新证据目录。测试使用 Python 3.12、Xcode、pkg-config 和 libpng。

```sh
bash spikes/avatar-h/native/build.sh "$D" "$PIN" -DPET_INSTRUMENTATION
bash spikes/avatar-h/native/probe.sh "$D" "$H"
python3 -B spikes/avatar-h/native/verify.py --binary "$D/Aetheria" \
  --avatar "$H" --c03 "$C" --resident 15575040 --output "$E"
```

最后一个参数组中的纹理字节数取自本机 H3 真实包审计，用于区分渲染路径。验证脚本只使用新的合成角色、会话、记忆、模拟回复与临时包副本。分别测试开关关闭、坏签名、移走主体、恢复、在途轮次、排队回复、两次主动邀请及进程清理。可见的角色必须提交后续帧。程序不会切换系统账户、截屏或修改系统权限。

实看构建省略 `-DPET_INSTRUMENTATION`。在已有原生开发启动环境中增加 `AETHERIA_ENABLE_H_STAGE=1 AETHERIA_H_AVATAR="$H"` 启动该目录下的 Aetheria，或只设置开关后从菜单选择 H 签名包。不要把测试二进制、固定公钥、私有包、原件、连接信息和本机证据加入版本库。
