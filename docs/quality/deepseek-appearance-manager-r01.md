# 默认 DeepSeek 原生外观管理与独立预览 R01

macOS 桌宠现在可在一个「外观管理」窗中浏览默认 DeepSeek、栖光基础装和工作装。默认卡进入时显示蓝发女仆鲸鱼娘全身待机。点「平静」可看到半身表情，点「停止／恢复全身待机」可回到原图。实际桌宠的选择、手动模式和会话跟随由窗口下方的控件操作。[普通操作说明](../../spikes/avatar/pet/README.md#默认-deepseek-外观管理) · [规格](../ui-ux/screens/avatar-appearance-studio.md#10-macos-原生管理窗口-r01) · [机器记录](deepseek-appearance-manager-r01.json)

## 素材与实窗

本机精选清单 SHA-256 为 `fe9d6b828c9955d1e6fbfbfd0636fc30553598397178183ecb04a3a02e99644f`。透明待机 PNG 为 256×256，摘要为 `937c94356f26de07cab3dada9dd542809c402775032f5c420d7cd8e9b4367128`。八表情取自同一张 4000×665 JPEG，第 n 格自零起算，在 (500n+16, 82) 裁出 468×552。两种视图共用 Workshop 原件读取、源色域镜像和背向并腿帧下移 20 源像素的实现。机器记录列出逐件路径与摘要。[逐件来源审计](avatar-workshop-asset-rights-audit-2026-11-24.json)

证据根为 `/Volumes/SSD1/u-aetheria-evidence/deepseek-appearance-manager-r01/`。普通应用使用独立的本机 ad hoc 签名、启动资料和 Core。可观测 Renderer 另行构建。实窗图和视频按进程与窗口编号采集，屏幕倍率为 1×。代理目视检查实窗拼图，待机保留脚底、头饰和尾鳍，八张半身图的眼眉、嘴形及构图与表情板逐格对应。独立人工签收为 0。

| 项目 | 结果与证据 |
| --- | --- |
| 静态像素 | 八张实窗半身逐一对比全部源格，最近匹配均为所选原件。186×248 pt、372×496 pt 两档分别测浅深背景的待机和平静，四次恢复待机全幅 RGBA 差异像素均为 0。见 `visual-1/source-comparison/static.json`、`contact.png` 与同批原窗 PNG。 |
| 正常时钟 | 六条实窗录像按相位原图比对。上下各四相位，左右各八相位。向下末相位与结束待机使用相同源，末段时长查播放器赋图和完成记录。工作三相位。吃饭四相位的视频时间差为 365、365、352、3440 ms，完整保留末段。等待姿势保持至下次选择，动作计时器为 0。见 `motion-flush/video-verification.json`、`motion-flush/eating.mp4`。 |
| 控制与隔离 | 重播、播放中切平静、减少动态、最小化、隐藏后重开与恢复待机均走真实控件。处于默认自动或栖光手选时比较实际桌宠像素、偏好、模式和绑定。栖光 32 相位书本动作期间独立播完吃饭。切到栖光后分派旧 Workshop 命令，手选和偏好保持。见 `visual-185335/cases.jsonl` 和 `control-185643/cases.jsonl`。 |
| 默认交接 | 从半身、动作预览分别应用默认。实际桌宠绘制受阻时保留旧绑定。暂缓 Core 提交可观察到实际桌宠发出原待机摘要首帧，顶部仍为上一成功项，放行后才变为默认。见 `control-185643/cases.jsonl`。 |
| 缺件与竞争 | 临时精选包分别破坏待机、表情板，去掉吃饭帧或移除全套。待机不可用时仍可看有效半身与静态等待。延迟表情板读取后换卡和关窗，重开仍为新待机；单项读取坏数据保留上一成功图。见 `faults-190012/cases.json` 与同目录事件。 |
| 缓存与退出 | 当前可达路由共 28 个缓存键，含待机、表情板、动作及左向镜像。另有 8 个表情裁片和每 Renderer 至多 3 张缩略图。20 次开关面板时逐轮检查，关窗后的读取、预览缓存、图像、播放器和监听均为 0。播放期退出后缩略图和计时器也为 0。AppKit 可短暂持有一个已关闭的空窗口，退出回执记录进程返回 0。见 `lifetime-185819/cases.jsonl`。 |

## 普通应用与交付

普通应用证据由系统菜单、键盘、按钮、系统文件选择器和隔离资料取得。最终应用的构建提交、签名核验、阶段请求数和四组本地门禁汇总在证据根的 `delivery.json`。普通操作和受控会话分别见 `ordinary-final/ui.jsonl`、`follow-final/ui.jsonl`。开发失败与对应复测见 `attempts.json`。合并后的完整 Git 树清单与比较结果见 `merge-proof.json`。[PR #187](https://github.com/lgw2023/U-AETHERIA/pull/187) · [Issue #186](https://github.com/lgw2023/U-AETHERIA/issues/186)

机器记录列出各次短测的起止时间和退出码。本轮新增原画、真实外部 Provider 请求、新增 1800 秒常驻均为 0。DeepSeek、两套栖光衣装的完整常驻仍归原专项。[DeepSeek A2](avatar-a2-native-acceptance.md) · [基础装跟随](qiguang-pet-state-follow-r01.md) · [工作装三表情与跟随](qiguang-pet-work-expressions-r01.md)
