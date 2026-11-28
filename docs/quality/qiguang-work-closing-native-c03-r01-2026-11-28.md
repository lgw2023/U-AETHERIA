# 栖光工作装合书原生样本 C03 R01 验收记录

**2026-11-28 · macOS 原生原件、控制与生命周期专项通过。最终 DCO 提交的门禁回执及合并核对见 [PR #129](https://github.com/lgw2023/U-AETHERIA/pull/129)。**

关联 [Issue #128](https://github.com/lgw2023/U-AETHERIA/issues/128)。操作入口为[原生 brief](../art-direction/qiguang-work-closing-native-production-brief.md)和[本机任务（含可复制短版）](../art-direction/prompts/qiguang-work-closing-native-local-codex-2026-11-28.md)，结构化记录见[同名 JSON](qiguang-work-closing-native-c03-r01-2026-11-28.json)。

## 1. 已接受的前序

[PR #127](https://github.com/lgw2023/U-AETHERIA/pull/127) 已合并为 `c09babbcf15b53dd8e4c86fb9d08572942846d29`，[Issue #126](https://github.com/lgw2023/U-AETHERIA/issues/126#issuecomment-7233782981) 已 Completed。最终受测 head 为 `8b48b842cfe940814451d90b2bf9d7fda8d8390d`，受测与合并 tree 同为 `df816087e674c41940f606c6458e47d9f7dc696b`。

网页 R01 的 16 对静态、8 轮正常时钟播放和 8 份完成 JSON、12 项接缝、22 个控制场景及六次 Stop 零差已接受；完整四组 `0/0/0/0`、`clean_commit=true`。旧失败记录保留。固定网页原画源码至最终 DCO 提交仅变动 8 份文档，其余 735 个叶对象一致。细项归[前序报告](qiguang-work-book-closing-timing-c03-r01-2026-11-28.md)，不计入本轮原生实播次数。

## 2. 本次实现

新增独立 `qiguang-work-closing-sample/v1` 样本与 `qiguang-work-sample` AppKit 入口。四条 route 为 `work/WP01`、`work/WP04`、`work/WP05`、`work/WP03`；正常进入与 Stop 为 WP01，自然完成与活动减少动态为 WP03。减少动态开启时新加载静态 WP03，手选静态原件可用；隐藏取消并保留当时原件，恢复不续播。失败换包保留确认包和代次，活动分镜继续；成功换包取消旧播放并按当前设置静态进入。

时序从共享网页 core 导出，保留 **240/240/180/540 ms，总计 1200 ms**。共用 `WorkshopPlayer` 仍负责播放计时，共用 `PortraitView` 仍负责渲染。自然完成的内部 `portrait` 别名明确映射到 WP03，trace 保留播放器实际事件。独立入口不提供暂停/恢复。

新增自动驱动已接入 `native-workshop`。覆盖四姿势静态 **16 PNG / 4 份配对 JSON**、两轮完整正常播放、四相位 Stop/改选/减少动态/隐藏，以及静态 Stop、播放中截图拒绝、坏包不中断、普通/减少动态换包和 quit/EOF/程序关窗清理。故障场景的完整播放与两轮正常播放分开记数。每份静态 JSON 绑定四张密度/背景图，离屏 2× 不计为物理屏幕 2×。

正式驱动要求样本 `source_commit`、二进制 `build_source_commit` 与当前干净 HEAD 相同，拒绝 dirty 构建；`--binary` 同样检查。构建前后核对源码及编译输入摘要，驱动固定已校验 manifest 的字节摘要并逐进程核对。各段工程持时容差为 −15/+100 ms，累计边界及总时长为 −30/+150 ms；实际事件时间照录，视觉节拍另审。

## 3. Linux 开发记录

便携检查在 Linux、Python 3.12.14、Node v24.22.3 上完成。为聚焦组件，环境是从固定主线逐文件核验后建立的部分源码 Git 检出；下列组件提交不等同于完整远端 PR head，也不是最终四组门禁。

| 检查 | 实际结果 |
|---|---|
| 干净组件提交 | `23a0b304383b4ef8387b302c42b643fb4ee732d3`，运行前后干净 |
| 相关 unittest | **66/66**；新增准备/契约 18，新增驱动断言 15，既有 W06 相关 33；退出 0 |
| 原件准备与 verify | **4 route / 4 PNG / 4 segments / 1200 ms**；四张复制件与登记原件逐字节一致，1086×1448 RGBA8 |
| 合成准备与 verify | 4 route / 4 PNG，显式 synthetic，186×248 RGBA8 |
| 原生 PNG 字节校验器 | 精确提取的新 C++ 校验器在 Linux 编译；**21/21 夹具 + 4/4 原件流**与 Python 契约一致 |
| 构建来源记录 | **5/5**；稳定来源正确记录，HEAD/状态/同状态源码字节变化拒绝；dirty 构建标记后由正式驱动拒绝 |
| Shell / Python 语法及公共文件检查 | 通过；原图、私有样本与机器日志未入仓库 |
| AppKit 构建探测 | 退出 2，明确要求 macOS；未编译原生应用 |
| 原生专项驱动探测 | 退出 1，`status=not_run`；实际原件播放 **0 轮** |

unittest 日志 SHA-256：`6ba595a78dbfd77eb821f69ab3d3e5e78df1d5b2f3a8635be9220bdb2a3f72e8`。组件回执、两类 prepare/verify、原生平台拒绝和源码摘要见同名 JSON；机器证据留仓库外。C++ 字节校验通过仅说明 PNG 契约检查器的行为，不代表 AppKit 编译、窗口呈现或原画目视通过。

输入直接复用 `qiguang-work-book-closing-timing-c03-r01-2026-11-28.zip`，**19,384,664 bytes**，SHA-256 `08617f76af8b4ea0531e5f3b5887177121e854778a92d1d54a2d9a304a65ebbd`。本轮未新增原画、重打 ZIP 或修改旧包的历史状态。四原件身份及新代码摘要已在 JSON 锁定。

## 4. macOS 原件与画面

Mac 验收使用 arm64 macOS 26.5.1（25F80）、Xcode 26.6（17F113）、Swift 6.3.3、Python 3.12.13 和 Node v26.3.0。专项提交是 `8f6a1e1193c4eac891c9ce59987a4cb738183c62`，tree 为 `109285a262c658572842d49ff26533bcce356e34`。候选包含已合入主线的 [A14 PR #121](https://github.com/lgw2023/U-AETHERIA/pull/121)。修复后的自动化窗口使用浮动层级，以便在普通窗口上方保持可见。

旧 ZIP CRC 通过。清单 31/31，15 张离线板与 4 张原件均完整解码，四个源尺寸拼图单元逐像素等于原件。包内 `TIMING.json` 维持交付时的 `pending` 和 `playback_executed=false`。新样本四 route、四 PNG 均逐字节复制，原件和合成的 prepare / verify 均退出 0。样本及二进制均绑定该干净提交，`build_source_dirty=false`。实跑来源拒绝探针中，旧提交的 `--binary`、dirty 构建和旧样本各退出 1。

实际窗口为 **610×362 pt**，角色视图为 **186×248 pt**，静态取证时窗口有可见区域，backing scale 为 **1×**。逐张复核 **16 PNG**，四次 snapshot 各有一份绑定浅深底及离屏 1×/2× 四图的 JSON。图像尺寸分别为 186×248 和 372×496 px。两种背景下均可辨识短袖、腕饰、发丝与双靴，头脚完整，边缘目视无明显底色溢出。

| 姿势 | 查看 PNG 数 | 观察 |
|---|---:|---|
| WP01 | 4 | 展开双页，食指贴页、另一掌承托书底。 |
| WP04 | 4 | 窄 V 页口与竖起的书面清楚，指尖开始换位。 |
| WP05 | 4 | 书封转向正面，手指下移至书脊附近，托掌仍从书底承托。 |
| WP03 | 4 | 闭合封面竖持，腕饰完整，书底与托掌仍可分辨。 |

另运行普通窗口入口，由该进程的 AppKit 控件选中四姿势、单次播放、Stop 回 WP01，并经窗口回调退出。首次进入显示 WP01。输入为程序触发的控件动作。

## 5. 正常实播、控制与清理

两轮常规原件驱动各记录 WP01 → WP04 → WP05 → WP03 四次赋图和唯一完成事件，消费末段驻留后静止于 WP03。另以独立自有窗口的 ScreenCaptureKit 连续录像复核两轮真实播放的画面。录像范围为样本进程自己的窗口，全程无音频。录后逐轮查看固定 100 ms 时间格，并对 4.5 秒视频的 240 帧做姿势识别。两轮均可看到窄 V、封面转向及换握，闭书后姿势保持，头脚与轮廓无明显闪跳。录像解码观测与原生赋图时间分别记录。

配置为 240/240/180/540 ms，切换边界 240/480/660 ms，总计 1200 ms。下表均为原生 trace 实测，各段满足 −15/+100 ms，累计边界和总时长满足 −30/+150 ms。

| 批次 | 四段持时 ms | 三处累计切换 ms | 总时长 ms |
|---|---:|---:|---:|
| 原件驱动第 1 轮 | 240.472 / 240.592 / 180.595 / 540.718 | 240.472 / 481.064 / 661.659 | 1202.377 |
| 原件驱动第 2 轮 | 240.923 / 241.070 / 180.236 / 540.510 | 240.923 / 481.993 / 662.228 | 1202.738 |
| 窗口录像第 1 轮 | 241.119 / 240.171 / 180.836 / 540.758 | 241.119 / 481.290 / 662.126 | 1202.884 |
| 窗口录像第 2 轮 | 240.956 / 241.068 / 180.080 / 541.134 | 240.956 / 482.023 / 662.104 | 1203.237 |
| 活动坏包批次 | 240.137 / 240.314 / 180.441 / 540.321 | 240.137 / 480.451 / 660.892 | 1201.213 |

- 四个相位各完成 Stop、改选、活动减少动态、隐藏四种控制，共 16 案。四次相位 Stop 的 16 张额外控制 PNG 与 WP01 匹配，静态 Stop 的赋图摘要也一致。隐藏取消后保留当时图，恢复不续播，明确 Play 可以重播。
- 减少动态中允许静态手选，活动取消或禁播时显示 WP03。普通成功 reload 增加代次并回 WP01，减少动态下 reload 静态进入 WP03。静态坏包保留原图和代次，活动坏包保留原确认包并按原序自然完成。播放中 snapshot 拒绝且未写文件。
- 16 个相位取消和 1 个活动成功 reload 均观察至原定完成窗口之后，旧播放无迟到赋图。Quit、EOF、程序关窗三种退出均为 0，计时器、图源、缓存、存活子进程归零，监听随本次窗口关闭撤下。
- 合成专项独立通过，只有合成进程使用系统减少动态夹具。原件运行的系统偏好为关闭，样本内减少动态按钮完成了原件控制验证。
- 原候选三批专项因窗口可见区域丢失退出 1。首轮合成与原件各曾取得两轮完整赋图 trace，合成重试完成零轮，三批均未作为通过批次。故障回执保存在 JSON 索引所列的独立目录。

## 6. 工程门禁与证据

修复提交的本机四组 `contracts / synthetic / art-preview / native-workshop` 均退出 **0**，`clean_commit=true`。实际临时目录与证据均在可写 SSD 数据卷的仓库外目录。下表为脱敏相对路径与回执摘要。

| 证据 | SHA-256 |
|---|---|
| `intake/package.json` | `290f88a762fab5cd0589d1220c58e42614674f1ad8d28fd364d7b7b85ecf79b0` |
| `mac-review/build/build-source.json` | `6c4f2b7b0f874de45ebb5b1e790f7eee5c13009d377a5fe5034dd0ff2b14ad3e` |
| `mac-review/original-bundle/sample.json` | `35b19a1776ddb410771e39742001431f288b68c8eaa031b0f51b8eebc4dcaa90` |
| `mac-review/synthetic/summary.json` | `d1fcccf5e86ab3e49dbe8327bc30621de6baa70c98773cb8e8bde93907357655` |
| `mac-review/original/summary.json` | `b01eb27555c91bf99241f81ad9c0ce6d48de4574b13a7f340f6b31735c5c88e0` |
| `mac-review/visual/summary.json` | `610a67d43e44394d8757c228f3bfcc9bbcf0d8e5c1753f4712c14a1dd18b77ae` |
| `mac-review/visual/window.mp4` | `1d53d4656c0300e653e8808148c830df2180d0c93b9607dd175c1d1d4346c031` |
| `mac-review/ordinary-ui/stdout.ndjson` | `42df72ec26746cc127b40683f36c5a40e1cc93bf770b113e4c785c4ff2cb2799` |
| `mac-review/u-aetheria-checks-o15s5ofo/summary.json` | `82dd8b2a022701beff9332d4edbc91fe49c98c8c8af71471dd92e1a50a9dfca1` |

最终干净 DCO head 的重新取证、四组退出码、受测 tree 和合并 tree 由 [PR #129](https://github.com/lgw2023/U-AETHERIA/pull/129) 登记。物理 2×、iPhone、真实系统减少动态开关和生产衣装 Binding 留作专项。本轮沿用既有短时合成门禁，未新增 1800 秒常驻。GitHub Actions 保持关闭。
