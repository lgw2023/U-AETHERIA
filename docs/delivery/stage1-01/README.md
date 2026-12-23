# 总装任务单 01 · Stage 1 基线与桥接前审查

**主干双门禁与 H4 五类契约通过。#307 存在撤权缺口，#273 的 Release 预检未通过。** 两个 PR 保持独立，待总架构师评审。

2026-12-23，macOS 26.5.1 (25F80)，Apple M4，16 GiB，arm64，Xcode 26.6 (17F113)，Node v26.3.0，Python 3.12.13，jsonschema 4.26.0，PyYAML 6.0.3。测试只用合成角色、消息、图片和本地模拟服务。三个工作树独立建立，两个 PR 均为 detached HEAD。报告分支只提交脱敏结果。

| 对象 | 实测 SHA |
| --- | --- |
| [主干](https://github.com/lgw2023/U-AETHERIA/commit/3db99312ec6abc8e4e19608e1f9bd98590edaed0) | `3db99312ec6abc8e4e19608e1f9bd98590edaed0` |
| [#307](https://github.com/lgw2023/U-AETHERIA/pull/307) | `f88254ff93d8614fe2502e809480035d4ddedd43` |
| [#273](https://github.com/lgw2023/U-AETHERIA/pull/273) | `4cdbf7c95d4ea917d6cadc5a89f96d032c2e7ba2` |

## 1.0 · 双门禁

执行 `git fetch --all --tags --prune` 后逐位核对远端。以下各轮均使用同一干净主干，`clean_commit=true`。数字为进程退出码。

| Python 与本机证据编号 | contracts | synthetic | art-preview | native-workshop | local_checks | check_r | public_guard |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 3.15.2 · q5cbo7wf | 1 | 0 | 0 | 0 | 1 | 1 | 0 |
| 3.12.13 · wyls8cv5 | 0 | 0 | 1 | 0 | 1 | 0 | 0 |
| 3.12.13 · ctdnwwzj，独立复核 rcal / guardcal | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

运行入口为 `python3 scripts/local_checks.py --output-parent "$O"`、`sh scripts/check_r.sh`、`python3 -B spikes/avatar/public_guard.py`，O 指向仓外证据目录。R 复核覆盖 23 + 2 项 Python、97 项 Node、索引及原生源码边界。系统 Python 缺少 jsonschema，换到仓库指定的 3.12 隔离环境后消除该差异。并行负载下第二轮浏览器实时时钟用例在 pose-preview-browser.test.cjs 第 1380 行漏采第 2 帧。第三轮原断言采齐 11 帧，未改测试。不能据单次复跑认定时序波动已消失。

[主干已有的 R portable checks 记录](https://github.com/lgw2023/U-AETHERIA/actions/runs/51104276650/job/157807382755) 对应同一 SHA，结论 success。远端工作流安装相同版本的 jsonschema 并调用 check_r.sh。该记录仅用于比对，验收依据为本机结果。

## 1.1 · Desktop 到 H4

默认 `spikes/avatar/native/build.sh` 与可选 `spikes/avatar-h/native/build.sh` 编译均为 0。后者自带 `-DAETHERIA_OPTIONAL_SKIN`，测试追加 `-DPET_INSTRUMENTATION`。可选路径运行时设置 `AETHERIA_ENABLE_H_STAGE=1`。默认产物的符号表没有 OptionalSkin 或 HNativeStage。默认宿主在开关关闭和强制开启时均只显示基线或纯聊天，defaultverify 和 defaulton 均为 0。

H 夹具由 verify-signed.sh 生成，18 个平面，纹理连同目标帧共 4,423,680 字节。基线外观使用 shapes.py 生成的 448 × 160 合成 pose-v1，临时签名后用默认宿主 `--check-avatar` 完成验签和 GPU 试绘，退出 0。开发宿主的回退测试用同一份已验载荷。未用私有 C03 或发行密钥。pose-v1 不占 StagePool，按持续可见、透明、帧号增长和池峰值 0 判定。纯聊天要求不可见、池峰值 0。首次照用 C03 专用判据超时，后续只在仓外调整夹具识别并增加拒绝场景。

真实闭环由 aetheria_m0/desktop.py 的 socketpair、Desktop.mm、Window.mm、OptionalSkin、DesktopReceipt 和合成 Core 事件记录共同验证。H 探针与合成签名包检查均为 0。前两次适配后的运行出现 bubble_occluded，前两条事件没有连续满足展示条件，退出 1。保留原 65 秒限时与双展示断言，错开其他窗口负载后 hv4 退出 0。两次均记录 metal/invite-presented 和 displayed_at，首条随后 suppressed，次条 closed。未把仅收到心跳、无呈现的事件算作展示。

| 类别 | 实测输入与判据 | 结果 |
| --- | --- | --- |
| 换绑 | Window 回调切代，旧包、已见事件、退役命令及语音标识清空，旧代包拒绝，新代 sequence 从 1 接受。仅替换外观时 binding、包、序号及去重记录保留。实窗换载时 Host/Core、角色、会话、轮次和记忆保持一致 | 通过 |
| 过期 | 已过期和超长包被拒，旧包和到期时间未更新。固定时钟下 +2000 ms 接受、+2001 ms 拒绝。socketpair 在 649 ms 仍可用，650 ms 失效，前后两次 heartbeat 均未续租 | 通过 |
| 重复 | 相同 sequence 和退役 command_id 被拒。当前命令可携更高序号刷新，重复 invite.event_id 不再次产生脉冲 | 通过 |
| 包拒绝 | 缺签、签名链接、主体链接、坏签、运行中移走主体均撤下 H。恢复有效文件后重新加载 | 通过 |
| 回退 | 两条独立路径均经历上述故障并恢复。已验 pose-v1 持续出帧，无包退至纯聊天。在途轮次可取消，排队回复完成，子进程及 socket 清理 | 通过 |

证据索引为 hfixture、preflight、defaultbuild、defaultverify、hbuild、hprobe、boundary、lease、hv4。boundary 在仓外复制 Window.mm，直接调用原 apply / replaceStage，跳过启动和回写。lease 使用真实 project 和合成单调时钟。两项各为 0，真实回执另由未替换回调的可选宿主验证。

## #307 · 替身契约

结论为中止、切会话通过，撤权存在缺口。原版 `side-dock/build.sh --test` 退出 0。仓外替身通过 DockRuntimeServices 注入，复用真实 PerchPanel、DockChatView 和模拟聊天存储，替换流句柄及主动服务的回执计数。dockfinal 退出 0 表示观测完成，下面两项缺口均已复现。未连接 A 或 H4，未改 #307。

| 场景 | 观测 | 判断 |
| --- | --- | --- |
| 手动停止、收起 | 两条路径各取消一次，streaming 变为假。新流运行时给旧流投递迟到 final，新流未被结束 | 通过 |
| 在途切会话 | 替身在 selectConversation 入口核验前一流已取消。A → B → A → B 保留 A 与 B2 两份草稿，旧回调未污染 B 的消息或草稿 | 通过 |
| 忙时投递、带提示关闭 | 忙时收到 suppressed。正常替换先抑制再 invalidate 并清除 deliver。关闭面板清理提示与定时器 | 通过 |
| 直接撤权 | 已显示提示时调用服务 invalidate，deliver 已清空，300 ms 后面板仍持有提示，终态回执数为 0。随后 close 才收到 1 条 suppressed，invalidate 总计 2 次 | 缺少主动撤下和即时终态 |
| 旧回调越过替换 | 保留旧 deliver，调用面板内部 connectProactive 更换替身后重放旧回调。旧提示再次进入面板，旧服务回执数保持 2，新服务在关闭时从 0 增至 1，收到旧任务的 suppressed | 缺少来源与代次校验 |

复核位置为 DockChatView.mm 的 switchTo、stop、beginReply，PerchPanel.mm 的 connectProactive、showWhisper、dismiss、close。现有约定为每个面板一套不可变服务，重放试验专门模拟未来桥接中的迟到投递。正式接入前应明确撤权时谁负责撤下提示、结束旧投递、拒绝迟到回调，终态须回到原投递来源且只处理一次。这里没有实现桥接。

### PerchTests 常驻基线

仓外 Tests.mm 副本给无图组增加与九槽组一致的 testHUD → testChaos → measureIdle 入口，将 180 秒窗口设为 1800 秒。固定种子 0x59a19，完成 50 轮交互后开始计时。九槽为 2 张基础姿态和 7 张表情，均用 2048 × 2048 合成 PNG，断言 dualPose 和 slotCount=7。首次九槽预热在 Tests.mm 第 1737 行中间帧断言退出 134。相同二进制重跑通过，保留异常，未放宽断言。两组同时常驻，期间有其他本机验收负载。

| 指标 | 无图 | 九槽 |
| --- | ---: | ---: |
| 2026-12-23 UTC+8 | 08:54:04–09:24:04 | 08:53:38–09:23:38 |
| 单调时长 / 样本 | 1800.001 s / 121 | 1800.002 s / 121 |
| phys_footprint 最小 / 中位 / 最大，MiB | 33.94 / 34.03 / 38.70 | 36.55 / 36.59 / 44.24 |
| RSS 中位 / 最大，MiB | 13.31 / 39.97 | 13.64 / 62.97 |
| CPU 累计秒 / 平均占单核 | 5.7610 / 0.3201% | 5.5061 / 0.3059% |
| vmmap 进程历史峰值，含预热，MiB | 54.5 | 73.6 |
| 进程退出码 | 0 | 0 |

每 15 秒取 TASK_VM_INFO，另在约 35、845、1655 秒执行 vmmap -summary。下表单位为 MiB，按 vmmap 的 DefaultMallocZone 汇总，列内相加使用原始精度后再取整。

| 槽数 / 样本 | 物理占用 | DIRTY | SWAPPED | 两者之和 | 已分配 | 碎片 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 / 1 | 34.6 | 2.89 | 20.9 | 23.79 | 14.5 | 9.20 |
| 0 / 2 | 34.0 | 3.77 | 19.8 | 23.57 | 14.6 | 8.97 |
| 0 / 3 | 34.5 | 3.66 | 20.2 | 23.86 | 14.1 | 9.68 |
| 9 / 1 | 37.0 | 0 | 24.3 | 24.30 | 15.0 | 9.30 |
| 9 / 2 | 36.6 | 3.67 | 20.6 | 24.27 | 15.0 | 9.30 |
| 9 / 3 | 36.6 | 3.53 | 20.8 | 24.33 | 14.5 | 9.75 |

九槽常驻物理占用中位数高 2.56 MiB，三次默认分配区 DIRTY + SWAPPED 中位数高约 0.51 MiB。中段 CG raster data 从 0.33 增至 1.30 MiB，CoreAnimation 从 0.39 增至 1.20 MiB。各类统计的取样时刻、计量方式不同，不能直接相加归因。两组退出均确认无残留窗口、快捷键、监视器及定时器，进程已结束。原始记录只留本机，脱敏数据见 [时序](perch-samples.csv) 和 [分类](perch-vmmap.csv)。

## #273 · 独立 iOS 验收

iOS 26.5 Simulator，合成 JPEG、PNG 及超限 PNG。首轮两种构建各有独立 iPhone 17 Pro，后续改用独立 iPhone 17 Pro Max 串行运行。未接入 #307。未做真机、VoiceOver 实听、跨设备或真实模型验收。

| 入口 | 17 Pro | 17 Pro Max |
| --- | --- | --- |
| `clients/ios/scripts/validate.py` | 1，9829gqj_，Debug UI 29/31 | 0，wx3w_su6，Debug UI 31/31，原生回执与清理核对通过 |
| `LocalPortraitFeedbackTests` | 0，5/5，未跳过 | 未另跑 |
| Release `LocalPortraitPhotosUITests` | 65，4/5，轻触专项通过 | 65，2/5，轻触专项单跑仍为 65 |

两轮 validate.py 的工作树均干净。退出码均为 0 的阶段包括 dialogue-contracts、core-bridge、renderer-python、renderer-node、renderer-browser、swift-package、core-network、history-network、search-network、conversation-network、management-network、reset-network、role-network、memory-network、persona-network、simulator-build。最后的 simulator-ui-tests 依次为 65 和 0。首轮 testCoreContextReset 键盘未隐藏，testCoreManagementNormal 新标题前保留旧文字。复跑只将外层阶段超时设为 4500 秒，31 项均按原断言通过，UI 用时约 2955 秒。

Swift 包同名单测在 Mac 也通过 5/5。模拟器直接指定库 scheme 未配置 test action，退出 66。改用 AetheriaPreview-Package 后，独立探针 main.swift 与 @main 组合编译失败，退出 65。命令行追加 `OTHER_SWIFT_FLAGS=$(inherited) -parse-as-library` 后通过 5/5。未改被测源码。

### Release 失败与补测

- 17 Pro 首轮轻触后出现“你好”，随后恢复静息，前后像素一致。暂停期间禁用打招呼，切页和退后台后仍暂停。恢复后离页再返回时短反馈消失。替换和清空后复位，未增加 Mock 发送数。另一个冷启动布局用例在系统照片选择器等待关闭超时。
- Pro Max 的冷启动布局用例通过。轻触后暂停控件未通过完整可见断言。冷启动替换用例在照片网格边界检查失败，之后的选择用例未见预期空状态。这些失败需要区分，后者可能受前一个用例已保存状态影响。
- Pro Max 单跑轻触用例再次止于 LocalPortraitPhotosUITests.swift 第 259 行。原始测试连续 12 次拖动 40 点，录屏中滚动位置几乎未变。仓外仅对 UI 测试做诊断，保持 App 和 Packages 原样。按钮可命中，底边约 877.33 点，可见区底边 873 点。将最小拖动距离调至 120 点后控件完整可见。补测 testGateForeground 通过，反馈过程中退后台再返回恢复静息，暂停后结束进程再启动可再次互动。原流程随后在系统照片网格的矩形包含断言失败，补测组整体退出 65。
- 在 17 Pro 上串行再跑时，轻触、冷启动布局、替换与清理三项通过。第四项重启后等待空状态超时，XCTest 在收集错误信息时超过 180 秒不再推进，结束本轮，退出 143。第五项未执行。各轮分别计数。
- 在所有模拟器已关闭的情况下重启当前用户的模拟器启动助手和 CoreSimulator 服务。Pro Max 恢复启动后，额外照片网格诊断因模拟器拒绝创建安装暂存目录而受阻，直接安装也失败。未能验证边界容差假设。后续 17 Pro 启动停滞，未进入新一轮测试。两个挂起进程均已停止，未更改系统权限。三个专用模拟器已清理。

**#273 暂不通过。** Debug 全套与反馈单测通过，17 Pro 两次通过轻触专项。原版 Release 套件尚无单轮 5/5，Pro Max 的暂停按钮可达性检查可复现失败。应先修正并复核滚动定位及照片选择测试，再对干净候选完整重跑。当前证据不能判定用户一定无法点击该按钮。证据索引为 Feedback3、Photos、Photos2、MaxFeedback、Extra、photos3，原始 xcresult 仅留本机。

## 总装决策

Stage 1.0 和 1.1 在指定主干通过。#307 的实时撤权、旧回调和回执归属仍需明确，#273 的 Release 交互验收未通过。提交总架构师评审，暂不进入 Stage 1.2 换载槽接入或 Stage 1.3 正式桥接。未合并、安装发行版或更改冻结边界。
