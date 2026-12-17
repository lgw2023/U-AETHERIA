# macOS 常驻桌宠

日常使用可一次准备个人应用程序目录下的 U-AETHERIA.app，在 Finder 中双击后通过「本机连接」启动自有 Host 或连接指定目录。准备命令、依赖修复、凭据来源及退出行为见[本机安装说明](../../../docs/operations/macos-installation.md)。

Finder 启动的自有连接支持项目专用钥匙串凭据。先在「文字服务…」保存并离线核对草稿，再从「本机连接」管理已核对的目标，确认停止自有连接。在安全输入框保存或替换 key，也可移除。重开同一资料后，首次启用仍需在「文字服务…」重新核对并显式应用。连接页显示已选目标，服务页显示当前生效路由与剩余额度。

开发 CLI 在仓库根目录运行，环境为 macOS、Xcode 和 Python 3.12。以下命令打开独立的透明 AppKit 窗口，菜单栏的鱼形图标提供恢复、衣装、动作、缩放、移屏和退出入口。

```sh
python3.12 -B spikes/avatar/pet_window.py
```

桌宠原型首次启动使用 **186 × 248 个逻辑点**，位于主屏工作区右下角。之后优先恢复已保存的位置与大小。驻留测试使用相同的初始尺寸，Metal 对照窗在 Web 窗口左边稍作错开。启动记录读取 AppKit 的实际宽、高与 backing scale。

默认显示 **DeepSeek 蓝色大肥鱼**，取自深海工坊 DeepSeek 的透明正面待机帧。启动时用 `--appearance` 选择形象，例如 `python3.12 -B spikes/avatar/pet_window.py --appearance Claude`。参数接受 DeepSeek、GPT、Gemini、Claude、Kimi、Qwen、GLM 和 Grok。这项选择只对本次启动生效。Qwen、GLM 使用白底全身立绘，其余六款使用透明 Q 版待机帧。


## 栖光基础装自然待机

在桌宠设置选择「安装或修复眨眼原画…」，指定本机冻结的 R03 ZIP，或由该 ZIP 派生的 `natural-idle-r01.plist`。资源状态显示「眨眼原画已校验」后，切换至栖光基础装、恢复自动表现，并勾选「自然待机」。新安装及旧配置升级时此项默认关闭。重新打开桌宠会读取保存的偏好，并按当时的会话、衣装、窗口可见性及动态设置重新判断资格。

正常待机时每次等待 4–9 秒，然后按 B01、B02、B01 各 70、80、70 ms 眨眼并回到 E02。选择表情后保留手选画面。恢复自动表现后重新等待。桌宠菜单中的 Stop 可在等待中使用。缺少或损坏眨眼包时继续显示已有 E02，在同一设置中重新安装即可修复。Core 重启后，若原衣装租约已失效，在外观管理选择「重试恢复」。桌宠重新取得有效 E02 后会抽取完整间隔。资源版本、运行摘要及原生验收见[低频自然待机质量记录](../../../docs/quality/qiguang-natural-idle-r01.md)。

## ART-W06 栖光 C03 原生样本

独立入口使用共用 `WorkshopPlayer` 和 `PortraitView`，显示C03中性首帧、全身/半身各八表情及R02完整取放书一轮。默认桌宠仍按上面的入口启动。当前样本代码已实现，Mac实际运行与原画审阅见[阶段记录](../../../docs/quality/qiguang-native-sample-c03-r01-2026-11-27.md)。

`W06_OUT`是新建的仓库外输出目录；三个素材变量指向已验收全身八图、半身八图和R02原图目录。按[完整任务](../../../docs/art-direction/prompts/qiguang-native-sample-local-codex-2026-11-27.md)在当前Mac账户执行：

```sh
python3 -B spikes/avatar/pet/qiguang_sample.py prepare \
  --asset-root "$W06_FULL" --asset-root "$W06_HALF" \
  --asset-root "$W06_CYCLE" --output "$W06_OUT/original-bundle"
python3 -B spikes/avatar/pet/qiguang_sample.py verify "$W06_OUT/original-bundle/sample.json"
sh spikes/avatar/pet/build_qiguang_native_sample.sh "$W06_OUT/build"
"$W06_OUT/build/qiguang-native-sample" \
  "$W06_OUT/original-bundle/sample.json" "$W06_OUT/manual"
```

准备器按来源索引核验并逐字节复制，保留43路/42唯一PNG，E02/P00共用原件。时序直接导出现有网页core的32段/8360ms；中性首帧、自然完成、Stop、隐藏与减少动态落回全身P00。静态表情保持到下一次选择。失败reload保留已确认包；成功reload取消旧序列并回中性。该本机私有包不改变生产资源契约，也不接Core自动状态。

自动专项使用同一窗口和真实播放器事件：

```sh
python3 -B spikes/avatar/tests/run_qiguang_native.py --synthetic --output "$W06_OUT/synthetic"
python3 -B spikes/avatar/tests/run_qiguang_native.py \
  --sample "$W06_OUT/original-bundle/sample.json" --output "$W06_OUT/original"
```

驱动默认在其新输出目录编译；已有本轮二进制可显式传`--binary`。合成系统动态夹具只在合成进程使用，实际/有效值均记录，原件模式尊重真实系统设置。自动运行写事件、静态PNG/配对JSON和summary；正常计时期间不截图，snapshot拒绝播放中的舞台。1×/2×是共用视图离屏密度，窗口186×248pt与实际backing scale分别记录。

直接自动化时，二进制加`--automation`，stdin按行传JSON，带`request_id`和`op`。命令包括`select`（`form`+`expression`或`pose`）、`play`、`stop`、`reduce`/`hide`（`value`）、`snapshot`（`label`）、`state`、`reload`（绝对`sample`路径）及`quit`。stdout与`session.ndjson`输出真实回执/追踪，`message_seq`和`player_generation`用于完整性核对；EOF也清理并退出。此入口未提供暂停/续播，隐藏恢复保持静止。

## ART-W06 工作装合书原生样本 R01

[Issue #128](https://github.com/lgw2023/U-AETHERIA/issues/128) 提供独立四 route 样本，复用已验收的 WP01/WP04/WP05/WP03 原件和网页 `work-close` 时序，使用现有 `WorkshopPlayer` / `PortraitView`。原生原画专项已通过，最终 macOS 干净提交回执见 [PR #129](https://github.com/lgw2023/U-AETHERIA/pull/129)。规格见[原生 brief](../../../docs/art-direction/qiguang-work-closing-native-production-brief.md)，完整复现见[本机任务](../../../docs/art-direction/prompts/qiguang-work-closing-native-local-codex-2026-11-28.md)，实际结果见[阶段 MD](../../../docs/quality/qiguang-work-closing-native-c03-r01-2026-11-28.md) / [JSON](../../../docs/quality/qiguang-work-closing-native-c03-r01-2026-11-28.json)。

输入直接使用上一轮 `qiguang-work-book-closing-timing-c03-r01-2026-11-28.zip`，19,384,664 bytes，SHA-256 `08617f76af8b4ea0531e5f3b5887177121e854778a92d1d54a2d9a304a65ebbd`。不重新绘图或修改原 ZIP。`WORK_NATIVE_RAW` 指向解压后的 `raw/` 绝对路径，`WORK_NATIVE_OUT` 为已存在、可写的仓库外绝对父目录；以下子目录均使用新路径。

```sh
python3 -B spikes/avatar/pet/qiguang_work_sample.py prepare \
  --asset-root "$WORK_NATIVE_RAW" --output "$WORK_NATIVE_OUT/original-bundle"
python3 -B spikes/avatar/pet/qiguang_work_sample.py verify \
  "$WORK_NATIVE_OUT/original-bundle/sample.json"
sh spikes/avatar/pet/build_qiguang_work_sample.sh "$WORK_NATIVE_OUT/build"
"$WORK_NATIVE_OUT/build/qiguang-work-sample" \
  "$WORK_NATIVE_OUT/original-bundle/sample.json" "$WORK_NATIVE_OUT/manual"
```

准备器只检查显式素材目录内登记的四个 basename，可重复传 `--asset-root`，不递归扫描。核对来源、字节数、摘要和 1086×1448 RGBA8 后逐字节复制为四个独立图源；生成私有 `qiguang-work-closing-sample/v1` 的 `sample.json` 与 `images/`，记录实际 Git HEAD、来源索引和共享时序摘要。输出须与输入互不包含，失败清理本次新输出。该入口与上面的 C03 43 路/42 PNG 样本分开，W07 固定输入和默认 DeepSeek 入口保持。

四 route 为 `work/WP01`、`work/WP04`、`work/WP05`、`work/WP03`，时序从网页 core 直接导出 240/240/180/540 ms，总计 1200 ms。正常加载、Stop 和普通成功 reload 显示 WP01；自然完成或活动减少动态显示 WP03。减少动态已开时新包/成功 reload 以 WP03 静态进入，手选四个静态图仍可用，Stop 固定 WP01。隐藏取消并保留当前图，恢复可见不续播，明确 Play 才开始新一轮。本切片不提供暂停/恢复。

自动专项使用真实窗口与共用播放器的赋图事件，先合成、再原件：

```sh
python3 -B spikes/avatar/tests/run_qiguang_work_native.py \
  --synthetic --output "$WORK_NATIVE_OUT/synthetic"
python3 -B spikes/avatar/tests/run_qiguang_work_native.py \
  --sample "$WORK_NATIVE_OUT/original-bundle/sample.json" \
  --output "$WORK_NATIVE_OUT/original"
```

驱动默认在本次输出目录编译，也可显式传 `--binary`。两条路径均强制样本 `source_commit`、二进制内置 `build_source_commit` 与当前干净 Git HEAD 相同，且 `build_source_dirty=false`；不同提交、dirty 构建或当前工作树不干净会自动拒绝，结束时继续核对提交与工作树未变。单独准备夹具可用 `qiguang_work_sample.py prepare --synthetic --output "$WORK_NATIVE_OUT/synthetic-bundle"`，它与原件输入互斥。二进制的 `--fixture-system-reduce-motion on|off` 只接受合成样本，真实系统值和有效测试值同时记录，不写系统偏好；原件模式尊重真实系统设置。

静态基线为四次 snapshot，每次浅/深底 × 离屏 1×/2× 四图，共 **16 PNG / 4 份配对 JSON**。文件为 `label-{1|2}x-{light|dark}.png` 与 `label.json`；同次 JSON 绑定四图和实际 state。窗口视图为 186×248 逻辑点，PNG 为 186×248 / 372×496 px，实际 window/backing 单独记录。2× 离屏不算物理 2× 屏幕。至少两轮完整原件实播的 native trace、实际每段持时和人工目视分别留证；snapshot 拒绝运行中的舞台，控制额外截图另计。

原生调度的工程容差为每段持时 **−15 / +100 ms**，累计切换边界及总时长 **−30 / +150 ms**。共享配置仍为 240/240/180/540 ms；summary 逐段记录实际持时、边界与总时长，视觉节拍按真实原件播放另行审阅。

直接自动化给二进制加 `--automation`，stdin 逐行 JSON 带唯一 `request_id` 与 `op`。支持 `select`+`pose`、`play`、`stop`、`reduce`/`hide`+布尔 `value`、`snapshot`+`label`、`state`、`reload`+绝对 `sample` 路径、`quit` 与 `close-window`。`pause`/`resume` 返回不支持。stdout 和 `session.ndjson` 保留实际 ACK、state、真实播放器 trace；自然完成的 `image_key=portrait` 在本样本映射到 `work/WP03`，以 route 和源图摘要核对终态。

坏包 reload 在候选完整核验失败后保留旧包、generation 与原播放，静态场景保留原图。成功 reload 换代并取消旧序列，不自动播放。`quit`、EOF、关窗分别输出清理状态；`close-window` 调用真实 `NSWindow` 关窗路径，证据标记为程序触发的原生关窗。自动化结果保留失败尝试，原件逐图和实际窗口观看须另外记录。本轮不新增 1800 秒常驻，生产工作装绑定、物理 2× 与 iPhone 继续各自专项。

## DeepSeek 默认形象的 GIF 演示关键帧

项目 Release 草稿中的 `deepseek-pet-window.gif`（186 × 248，31 帧，8.84 秒，无限循环）是现有蓝色大肥鱼/鲸鱼娘桌宠的实窗演示，不是另一套临时概念图。用户提供的关键帧截图标出了：0.00 秒待机、1.37 秒吃饭、2.09 秒吃饭动作延续、5.99 秒半身表情、7.99 秒回到待机。逐帧审计记录：第 0、26–27、30 帧为待机；第 1–25 帧为钢盆吃饭；第 28–29 帧为半身近景表情。详细帧时长、hash 与来源链见[素材审计](../../../docs/quality/avatar-workshop-asset-rights-audit-2026-11-24.json)。

## 播放动作与切换表情

右键点击桌宠，或点菜单栏的鱼形图标。以默认的 DeepSeek 为例。

1. 选“角色动作 → 休闲”。蓝色大肥鱼拿起钢盆吃饭，四帧依次播放 **370 / 360 / 360 / 3420 ms**，总计 4510 ms；最后一帧保持约 3.42 秒，随后回到待机。该时序来自已审计 GIF，仅覆盖 DeepSeek 的休闲动作；其他角色保持原有时长。
2. 选“角色动作 → 工作”可以看她在工位上操作潮汐仪。“等待确认”单独显示工位等待姿势，持续到下一次选择。
3. 选“角色表情 → 惊讶”，再选“闭眼轻笑”。窗口显示当前角色的半身表情图。动作或表情菜单中的“待机”都能切回原来的全身形象。

| 本机素材 | 右键菜单 |
| --- | --- |
| DeepSeek、GPT、Gemini、Claude、Kimi、Grok | 角色动作提供前后左右四向原地行走、休闲、工作和等待确认。向左行走使用向右序列的水平镜像。 |
| 以上六款，以及 Qwen、GLM | 角色表情提供自然微笑、平静、惊讶、害羞、鼓腮、闭眼轻笑、认真和委屈。八格均来自当前角色自己的表情板。 |

行走、工作和休闲各播一轮后回到待机。中途选择另一项会立即替换当前画面。GIF 演示中的 5.99 秒半身近景属于剪辑插入的静态特写，不是原生吃饭动作的第五帧；原生吃饭序列仍是四帧全身动作，结束后回到全身待机。表情与等待姿势保持到下次选择。隐藏、睡眠、暂停动作或开启减少动态时，正在播放的序列会结束。静态表情仍可手动选择。这里的菜单控制当前窗口，前台预览器仍显示所选立绘。

### 本地素材与署名

将 2026-11-24 八模型精选 ZIP 解压到仓库的 `references/`，确认目录 `AI角色素材精选_八模型_2026-11-24/` 下可见 `01_立绘_ModelMuses/`、`03_透明动作_深海工坊/`、`04_表情_AI娘设定图集/` 和 `来源与授权/精选素材清单.json`。形象随启动从本机读取，按固定 SHA-256 校验。缺图时窗口显示角色名和素材缺失提示。新检出的仓库需单独准备素材。桌宠只列出帧齐全的动作，有表情板时才显示表情菜单。可选素材校验失败时，对应动作或表情会从菜单中省略。安装依赖为 Xcode 与 Python 3.12。

图库切出的工坊美术沿用上游 CC BY-NC-SA 4.0 条件。默认鲸鱼娘的署名链包括上善（原设）、ZipZipPipe（DeepSeek 女仆改设）、Small-tailqwq / dsh-deep-whale 和 JAdpp / dsh-whale-galgame。表情补全由 lmy414 / AI 娘设定图集提供，使用时按八列裁去图板标题与页脚。补全部分按 CC BY-NC-SA 4.0 记录，保留各角色原始设计署名。各款的原画、派生图及再分发条件见解压包的 `来源与授权/`。[工坊署名](https://github.com/JAdpp/dsh-whale-galgame/blob/8622b207806b1f77c5d44be800f4b650afe1148d/NOTICE.md)

拖动角色改变位置，右键打开操作菜单。在显式加载 Live2D 测试模型时，点击落在模型声明的命中区后，Coordinator 按当前偏好处理注视与资源声明的 Tap 动作。菜单里的“轻触角色”提供键盘及辅助功能入口。停止状态持续至用户恢复；系统减少动态和角色自己的减少动态偏好共同生效。通过“点击穿透”让整个窗口让出鼠标。可用菜单栏的“显示并恢复交互”或全局 ⌘⌥R 恢复，快捷键冲突时仍可从菜单栏或 Dock 唤回。桌宠为当前应用时也支持 ⌘R。

“状态与设置”分别显示 Host、Core、Renderer、角色和资源状态。“快捷聊天…”打开桌宠自己的文字窗口。设置 `--chat-app /path/to/Chat.app` 后，菜单另有“打开外部聊天应用”。窗口配置存放于本机私有目录 `~/Library/Application Support/U-AETHERIA/PetWindow`。需要隔离时传 `--state DIR`，目录由当前用户拥有、权限为 0700。偏好保存显示器 UUID、工作区相对位置、窗口宽度和显示控制。衣装沿用有版本和首帧约束的表现缓存。二者都由桌宠单独管理。

## 原生工坊验收

在当前 macOS 会话下，可仅检查 DeepSeek。`AUDITED_PACK` 指向已审计精选包的根目录，`PRIVATE_OUTPUT` 指向本次新建的私有输出路径；脚本创建隔离状态和测试 Host。

```sh
python3 -B spikes/avatar/pet/workshop_acceptance.py \
  --pack "$AUDITED_PACK" --output "$PRIVATE_OUTPUT" --model DeepSeek --cycles 3
```

`--model` 可多次指定，不传时检查全部八款形象。`--cycles` 默认 1，控制 DeepSeek 完整吃饭播放与中断后保持检查的重复次数。`summary.json` 保存原生图像赋值 trace 的时长和缓存计数，用于检查四帧顺序、回待机、旧动作是否覆盖新选择及重复操作后的缓存稳定性。trace 从首帧赋值计时，取代 PR #51 的轮询测时；它记录 `NSImageView` 图像赋值，不是屏幕实际呈现回执。

不依赖私有原画的 AppKit 合成测试可独立运行。每次运行使用独立输出路径：

```sh
bash spikes/avatar/tests/run_workshop_native.sh "$PRIVATE_OUTPUT"
```

同一脚本加入 `macos-15` CI，历史执行状态见[2026-11-25 原生回归报告](../../../docs/quality/avatar-workshop-native-regression-2026-11-25.md)。合成图检查裁切与镜像的像素算法；目标 Mac 原画的表情、头饰、锚点和清晰度已在 [AVA-A2](../../../docs/quality/avatar-a2-native-acceptance.md)独立完成审阅。本节回归不要求切换账户、修改系统权限或真实睡眠；下方 Live2D 多屏与系统睡眠专项不作为本节的前置条件。

## 从桌宠进入绑定会话

已有本机 Host/Core、角色和 Provider 配置时，在仓库根目录启动桌宠。将 `CORE_STATE` 设为该 Host 的私有状态目录。

```sh
python3.12 -B spikes/avatar/pet_window.py --core-state "$CORE_STATE"
```

1. 右键桌宠或打开菜单栏鱼形图标，选“快捷聊天…”。再次选择会聚焦同一个窗口。
2. 快捷聊天会根据当前角色、文字服务和绑定显示下一步。首次使用可直接点引导中的 **新建角色…**、**文字服务…**、**新建会话**。新建成功即绑定。看到 **继续新建** 时，点它核对上一次创建的结果。已有会话可选择角色和“会话 N”，点“绑定”。要开始新对话，选好角色后点“新建会话”。上方标题显示实际绑定，下拉框用于挑选。M0 会话用本机编号显示。DeepSeek 是桌宠外观，回复沿用 Host 配置的 Provider。
3. 输入文字，点“发送”。回车确认中文候选或换行。历史区在生成期间显示当前 attempt 的完整前缀，终态到达后展示 Core 已提交的消息。点“取消回复”可向 Core 请求取消正在生成的回合，窗口会分别显示请求结果和实际终态。
4. 关闭聊天后，桌宠继续跟随绑定会话。再次打开会重新加载历史与正在生成的回复。桌宠重启后使用同一 `--state` 和 `--core-state` 即可恢复。菜单中的“暂停动作”只控制表现。
5. 连接中断时，确认 Host 已启动，点“重新连接”。归档或失效时，重新选择角色和可用会话并绑定。提交失败时草稿保留在当前窗口，修正输入或恢复连接后再点“发送”。

launcher 在`--state` 指定的私有目录下的 `chat-binding.json` 中原子保存 Core 目录、角色和会话 ID。显式传入 `--character` 和 `--conversation` 可为该次启动指定绑定。UI 每次恢复都向 Core 校验。切换会话会退休旧原生代次，旧会话的生成可继续独立完成。原生播放器每 250 ms 采样 Core 选择的最新用户回合，短暂状态可能合并。缺少图像时仍可文字聊天。

### 选择消息并管理角色记忆

在已绑定的快捷聊天窗口点 **角色记忆**。标题显示当前角色与会话。候选与有效记忆覆盖该角色的所有会话，上方的消息选择框只列本会话已经提交的用户消息。

1. 发送“我喜欢咖啡”。在记忆窗口按序号和正文选择该条消息，点 **提取候选**。Core 返回候选时会打开详情，普通问候等未命中内容会显示“此消息未产生候选”。
2. 核对内容、主体、类型、版本和来源会话。**更多来源** 继续读取下一页。点 **接受** 后，看到“已保存到本机”即可结束。**查看此版本** 打开刚接受的准确版本。支持文字用途且当前路由可用时，**核对文字聊天用途** 可查看接收方和版本。点 **取消核对** 保留原选择，点 **允许此版本用于文字聊天** 才授权。版本已变化时按窗口提示重新选择。点 **拒绝** 会结束这条候选的审核。
3. 修改候选内容后点 **保存编辑（仍待审）**。有效记忆用 **保存纠正** 追加版本。输入时保留主题和完整格式，例如“喜欢：茶”“工作日：周五”“共同完成：散步”。Core 无法校验时会保留窗口内的编辑草稿并说明原因。
4. 在 **有效记忆** 输入关键词后点 **查询**，用条目选择框和 **下一页** 浏览。清空关键词再查询可查看全部有效条目。点 **停止使用** 并收到本机停止使用回执后，该内容退出新的记忆检索和投影，原始聊天仍可在原会话查看。
5. 审核结果未确认时，**重试原请求** 会携带同一份修改与原始版本。也可点 **刷新** 读取 Core 当前状态。遇到版本冲突时核对详情中的当前内容和版本，再决定是否保存草稿。重开窗口会重新读取 Core。

手动选动作或表情后，菜单“恢复自动表现”切回当前语义。暂停动作期间恢复自动选择仍须先解除暂停。重开窗口可恢复同一绑定的手动静态选择，已结束的手动动作保留待机姿势。

以下 Live2D 回归命令中的 MODEL 指向 Hiyori 样本。已有 Host 可通过 `--core-state` 连接。添加角色、会话及 operation 后读取真实回合的语义表现；关闭、最小化或隐藏桌宠均保留对话。独立启动的 Host 由其所有者管理。若用 `--start-host` 从本入口启动 Host，菜单“退出应用”会沿 Host 原有关闭路径收尾。Renderer 异常退出由 launcher 重新启动，同一私有状态目录只允许一个 launcher。

```sh
python3.12 -B spikes/avatar/pet_window.py --libs "$AVATAR_LIBS" --model "$MODEL" \
  --core-state "$CORE_STATE" --character "$CHARACTER" --conversation "$CONVERSATION" --operation "$OPERATION"
# 可选，启动并管理一个隔离 Host。provider-port 指向已经运行的本机合成 Provider。
python3.12 -B spikes/avatar/pet_window.py --state "$PET_STATE" --core-state "$CORE_STATE" \
  --start-host dsh --node "$(command -v node)" --dsh "$DSH" --provider-port "$PORT"
```

## 复现验收

`m0/runtime` 使用仓库锁定的 DSH 和 Node。下列命令在 zsh 中执行，输出文件位于私有临时目录。测试自行创建隔离 Host、Core、DSH 和合成 Provider。Cubism 回归显式传入 SDK 的 Hiyori 样本，用它验证同包 generation 竞争，模型及依赖配置见 [Spike B](../README.md)。

```sh
npm ci --ignore-scripts --prefix m0/runtime
OUT=$(mktemp -d)
ARGS=(--node "$(command -v node)" --dsh "$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js" \
      --model "$MODEL" --libs "$AVATAR_LIBS")
python3.12 -B spikes/avatar/pet/acceptance.py "${ARGS[@]}" --repeat 5 --output "$OUT/start.jsonl"
python3.12 -B spikes/avatar/pet/supervision.py "${ARGS[@]}" --output "$OUT/supervision.json"
python3.12 -B spikes/avatar/pet/displays.py "${ARGS[@]}" --repeat 3 --output "$OUT/screens.jsonl"
python3.12 -B spikes/avatar/pet/residency.py "${ARGS[@]}" --seconds 1800 --backend web --output "$OUT/web.jsonl"
python3.12 -B spikes/avatar/pet/residency.py "${ARGS[@]}" --seconds 1800 --backend metal --output "$OUT/metal.jsonl"
python3.12 -B spikes/avatar/pet/evidence.py startup "$OUT/start.jsonl" "$OUT/start.json"
python3.12 -B spikes/avatar/pet/evidence.py displays "$OUT/screens.jsonl" "$OUT/screens.json"
python3.12 -B spikes/avatar/pet/evidence.py residency "$OUT/web.jsonl" "$OUT/web.json"
python3.12 -B spikes/avatar/pet/evidence.py residency "$OUT/metal.jsonl" "$OUT/metal.json"
```

中断记录可用 `evidence.py residency-partial "$OUT/web.jsonl" "$OUT/web-partial.json"` 单独汇总，输出含请求时长、已观察时长和 `completed: false`。复现完整试验时，在新的私有输出目录分别运行上述 Web、Metal 的 `residency.py --seconds 1800` 命令，再用 `evidence.py residency` 核对完整结束标记、退出码和每次实际隐藏／恢复。30 分钟计划在第 7.5 和 22.5 分钟各隐藏 90 秒，采样程序会自动显示窗口。若手动提前恢复，报告会记录实际隐藏时长。

显示器夹具在 WindowServer 注册临时 HiDPI 输出，重排该输出，测试自己的下层窗口及全屏 Space。鼠标输入限制在专用测试显示器内。窗口辅助功能验收只对夹具启动的桌宠 PID 执行操作，需要测试终端已有辅助功能权限。生产桌宠的窗口和快捷键操作通过 AppKit 与 Carbon 完成。单实体屏若提供 HiDPI 模式，给 `displays.py` 加 `--single-retina` 会临时切换该显示器，核对 2× 后恢复原模式。夹具在异常退出清理及独立超时处也恢复原模式。WindowServer 虚拟屏接口仅编入单独测试工具；WebKit 服务 PID 仅在计量构建中查询。

真实睡眠验收可在有 `--trace` 的驻留窗口显示模型后，从系统菜单进入睡眠，再唤醒解锁。需保持测试 Host 与 Renderer 运行，至少经历一次真正的系统睡眠。命令将 powerd 的睡眠/唤醒时间与对应进程的资源释放、新 generation、衣装和 Core 回执对齐。单独发送 NSWorkspace 通知无法生成这项证据。

```sh
python3.12 -B spikes/avatar/pet/power.py "$OUT/web.jsonl"
python3.12 -B spikes/avatar/pet/power.py "$OUT/metal.jsonl"
```

Native 对照覆盖尺寸、位置、显示生命周期与驻留，完整动作仲裁取自 Web 主路径。公开测试使用合成输入。仅本机保存授权样本和运行库，许可范围继续沿用 [M2.0 清单](../../../docs/implementation/m20-live2d-renderer.md)。[M2.1 验收报告](../../../docs/implementation/m21-macos-pet-window.md)

合并后的八形象原生回归、隔离状态和重复运行命令见 [Workshop macOS 回归](../../../docs/quality/avatar-workshop-macos-regression-2026-11-24.md)。私有包查看及发布范围见 [逐件素材审计](../../../docs/quality/avatar-workshop-asset-rights-audit-2026-11-24.md)。

### AVA-A1 原生联动验收

在 macOS 登录会话和 Xcode 环境下，从仓库根目录运行。脚本会构建带测试探针的 AppKit 应用，启动独立 Host、Core、DSH 和可控的本地 Messages Provider。默认在内存中生成八列表情板和逐帧图像。额外传入 `--pack "$PACK"` 可使用已审计的真实 DeepSeek 素材，`--output /tmp/新的目录名` 可保留各次窗口运行的 JSONL。

```sh
npm ci --ignore-scripts --prefix m0/runtime
python3.12 -B spikes/avatar/pet/workshop_follow_acceptance.py \
  --dsh "$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
```

`workshop_visual` 记录当前 NSImageView 图像的 32 × 32 sRGB RGBA 像素摘要，`workshop_ack` 记录 Core 返回的实际回执。用 command_id 和 stages 对齐两者，可核对动作首帧、中断、结束后的表情和回合完成时的待机。脚本还验证手动优先、停止、减少动态、隐藏及合成睡眠通知、故障重启、缺失素材和会话归档。

## AVA-A2 原生视觉与绑定会话常驻

在仓库根目录设置 `PACK` 为已审计的精选包目录，`DSH` 为锁定版本的 `@deepseek-ai/dsh/lib/bin.js`，`PRIVATE_OUTPUT` 为新建的仓库外私有目录。各命令创建独立子目录。图像、原始事件和 Core 数据留在本机。生成对照图的 Python 环境需要 Pillow 及其 ICC 支持。

```sh
python3.12 -B spikes/avatar/pet/workshop_visual.py \
  --pack "$PACK" --output "$PRIVATE_OUTPUT/poses"
python3.12 -B spikes/avatar/pet/workshop_review_sheet.py \
  --images "$PRIVATE_OUTPUT/poses" --output "$PRIVATE_OUTPUT/manual-sheets"

mkdir -m 700 "$PRIVATE_OUTPUT/sequence-views"
AETHERIA_WORKSHOP_CAPTURE="$PRIVATE_OUTPUT/sequence-views" \
  python3.12 -B spikes/avatar/pet/workshop_residency.py \
  --pack "$PACK" --dsh "$DSH" --seconds 70 --interval 4 --output "$PRIVATE_OUTPUT/sequence"
python3.12 -B spikes/avatar/pet/workshop_review_sheet.py \
  --images "$PRIVATE_OUTPUT/sequence-views" --follow "$PRIVATE_OUTPUT/sequence/first.jsonl" \
  --output "$PRIVATE_OUTPUT/sequence-sheets"
```

`poses.json` 记录窗口逻辑尺寸、实际 backing scale 和赋图 trace。PNG 来自该窗口自己的 NSImageView。文件名带 `offscreen` 的图使用指定像素尺寸的 AppKit 位图。拼图先按嵌入 ICC 转为 sRGB，再分别合成浅、深底。自动序列的 `sequence.json` 将赋图序号、图像名与回执阶段、command_id 和 generation 关联。图像导出在独立短跑中启用。

```sh
env -u AETHERIA_WORKSHOP_CAPTURE caffeinate -di \
  python3.12 -B spikes/avatar/pet/workshop_residency.py \
  --pack "$PACK" --dsh "$DSH" --seconds 1800 --interval 30 \
  --output "$PRIVATE_OUTPUT/residency"
python3.12 -B spikes/avatar/pet/workshop_residency_report.py \
  "$PRIVATE_OUTPUT/residency" > "$PRIVATE_OUTPUT/residency-report.json"
```

驱动创建临时状态目录、合成 Provider、两个隔离角色和会话，启动真实 Host/Core/DSH 和绑定会话的原生窗口。计划在 25% 隐藏、30% 恢复、40% 重启 Core、60% 重启 Renderer、82% 再提交文字回合。`progress.jsonl` 每行带 UTC 与单调经过时间，记录计划阶段、PID、CPU/RSS、窗口、计时器、缓存与轮询计数。`first.jsonl` 和 `second.jsonl` 分属两次 Renderer 生命周期。样本间隔另计读取窗口和清空 trace 的控制通路耗时。

自然结束后，驱动退出两个窗口、请求 Host 关闭、检查已采样的测试 PID 消失并回收临时状态。手动中断可对驱动使用 Ctrl-C，保留独立输出目录供排查。本机各类常驻的完整时长为 30 分钟。默认调度的自动报告要求 `summary.json` 为 `complete`、连续实测满 1800 秒（30 分钟）、`clean_exit` 及离线核验成功。短跑标记为 `short`，中断或失败保留 `partial`。执行记录见[AVA-A2 报告](../../../docs/quality/avatar-a2-native-acceptance.md)。

A2 原画视觉与绑定会话常驻已经完成：186 × 248 pt、物理 1× 窗口和 2× 离屏图已审阅，连续常驻实测 2325.037 秒。背向并腿帧下移 20 个源像素、镜像颜色和 DeepSeek 表情裁切的修复随 PR #57 合入 `92e4f370426b6d0935b9b5cdd2b942ec5e1f2e44`。实际运行提交、76 组样本、资源指标及收尾过程保留在 A2 报告与[数值摘要](../../../docs/quality/avatar-a2-native-residency.json)中。物理 2× 显示器、WindowServer 呈现时钟和 iPhone 另列专项。

## 独立离屏审阅图库

新增 `workshop_visual_gallery.py` 用于日常逐格审阅，与上面的 `workshop_visual.py` 实窗/逐次赋图入口并存。`PACK` 仍指向已审计精选包，输出必须是仓库外的新目录。

```sh
python3.12 -B spikes/avatar/pet/workshop_visual_gallery.py \
  --pack "$PACK" --output "$PRIVATE_OUTPUT/gallery"
```

输出 `index.html`、`manifest.json` 和 164 张 PNG：待机、八表情及七动作的各帧位置共 41 个场景，每格包含浅/深背景与 1×/2× 离屏原生渲染密度。窗口基准为 186 × 248 逻辑点，使用当前播放器的 DeepSeek 裁切、背向帧放置和镜像实现。这里的 2× 不代表实际显示器 backing scale。

打开 `index.html` 可逐项选择“未审阅 / 通过 / 需修订”、填写观察并导出审阅 JSON。每次生成均默认未审阅，保留资产 SHA-256、代码来源及 `native_offscreen` 范围；不会自动沿用 A2 的美术结论。显式 `--synthetic` 可替代 `--pack` 检查工具，页面与记录始终标记合成来源。原画、导出图和观察记录保留在私有输出目录。

## 独立手动播放驻留

新增 `workshop_playback_residency.py` 运行真实 AppKit 工坊窗口和隔离测试 Host/Core，循环检查手动动作；绑定会话、DSH 与重启场景继续使用上面的主线 `workshop_residency.py`。

```sh
python3.12 -B spikes/avatar/pet/workshop_playback_residency.py \
  --pack "$PACK" --seconds 1800 --output "$PRIVATE_OUTPUT/playback-residency"
```

此入口预热全部图像后按墙钟测量，默认 1800 秒并完成正在执行的场景。循环包含六个完整动态片段、静态等待/表情、表情打断、隐藏恢复、减少动态与暂停恢复；原生 trace 检查旧帧覆盖、恢复重播、事件连续性和缓存计数。每 5 秒仅采样本次 Renderer 的 CPU/RSS，流式写入 `residency.jsonl`，原生事件另存 `native.jsonl`。`summary.json` 保存请求/实际时长、场景次数、资源趋势、最终计时器与 Core 数据对比，失败同样保留记录。完整常驻仍要求连续实测达到[项目约定](../../../AGENTS.md)的 1800 秒；更短运行只按实际时长记录。

脚本先检查原生菜单和动态设置。目标 Mac 开启系统“减少动态”时，原画路径沿用实际设置，明确报告动态动作不可用并保留诊断。本地原生检查使用 `--synthetic --fixture-system-reduce-motion off --seconds 120` 验证短时播放，再以 `--fixture-system-reduce-motion on` 检查正确拒绝。该夹具只向 instrumentation 测试进程提供输入，不写系统偏好；报告同时保留系统真实值与有效测试值，`--pack` 拒绝 fixture 参数。

与 PR #57 修复整合后的代码头 `7c371a0dc89cc4f97f22adba6a660b13831c68b9` 已通过 [Avatar CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662213) 的三个 job 与 [Docs CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662203)。原生 9 组、PortraitView 8 组、41 场景/164 张 PNG、最新 468 × 552 表情裁切及 `frame_drop` 检查通过；独立手动循环请求 120 秒、实测 123.083205 秒，属于合成短时回归，完整标准仍为 1800 秒。

A2 已完成的 2325.037 秒原画绑定会话常驻保留独立记录；整合前 `ee8dcb1` 证据在[本轮外观报告](../../../docs/quality/avatar-appearance-review-2026-11-25.md)中简要归档。本轮工具整合已完成，后续制作重点为栖光 P1 的正式女性母版与八表情。

## AVA-A18 快捷聊天长历史

在「快捷聊天…」绑定或重开会话，用「更早消息」「较新消息」浏览固定快照。「回到最新」读取新快照。旧页的回合菜单与「角色记忆…」来源菜单跟随可读范围，已选目标可继续操作。旧页发送和取消使用当前回合。[完整操作](../../../docs/ui-ux/screens/macos-chat.md#ava-a18-长会话阅读) · [A18 本机验收](../../../docs/quality/avatar-a18-history-window-acceptance.md)

Core 每页最多 20 条，整个响应最多 120 KiB。AppKit 保留两页、最多 40 条，已提交正文最多 256 KiB UTF-8。实时前缀沿用 A8 的 8,000 码点上限。空闲时仅刷新实时状态。两份专项使用隔离 Core、loopback DSH 与 AppKit 控件，输出目录须为仓库外的新目录。

```sh
export PYTHONPATH=.:spikes/avatar:spikes/avatar/pet
python3.12 -B spikes/avatar/pet/history_window_acceptance.py --dsh "$DSH" --output "$OUT/pages"
python3.12 -B spikes/avatar/pet/history_receipt_acceptance.py --dsh "$DSH" --output "$OUT/receipts"
caffeinate -di python3.12 -B spikes/avatar/pet/history_window_residency.py --app "$QA_APP" --output "$OUT/formal"
```

## AVA-A3 快捷聊天验收

需要当前登录的 macOS 会话、Xcode、Python 3.12、Node 和锁定版本 DSH。驱动创建自己的窗口、0700 状态目录、Host/Core 和 loopback Provider。合成表情板和工作帧在内存中生成。以下命令从仓库根目录执行，输出子目录须为新路径。

```sh
npm ci --ignore-scripts --prefix m0/runtime
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
A3_PRIVATE_OUTPUT="$(mktemp -d /tmp/a3-proof-XXXXXX)"
python3.12 -B spikes/avatar/pet/quick_chat_acceptance.py \
  --dsh "$DSH" --output "$A3_PRIVATE_OUTPUT/short"
python3.12 -B spikes/avatar/pet/quick_chat_acceptance.py \
  --dsh "$DSH" --output "$A3_PRIVATE_OUTPUT/full" --seconds 1800
```

短测通过真实菜单、选择框、NSTextView、发送和取消按钮驱动两个角色，校验两轮增量、权威历史、AppKit 赋图、Core 回执、切换与重启。测试对组合输入设置 marked text 并确认、插入换行、重复触发发送，也覆盖超长输入拒绝、私有 socket 短暂断连和归档恢复。常驻命令先执行相同闭环，再保持重启后的聊天和桌宠同时打开至少 1800 秒。

- `chat.jsonl`、`relaunch.jsonl` 包含测试窗口读数。按 operation 对齐 `chat_probe` 与 `workshop_visual`，再按 command_id、generation、stages 对齐 `workshop_ack`。digest 取自原生 NSImageView。
- `resources.jsonl` 记录常驻起止、单调时长、CPU、RSS、子进程、窗口与跟随计时器。测试退出后检查两次 Renderer 正常退出、计时器清理和已观测的 Host/Core/DSH/Renderer PID。
- 脚本退出码 0 且 `summary.json` 的 `status` 为 `passed` 表示通过。完整模式还须有 `elapsed_s >= 1800`、资源样本和空的 `remaining_owned_pids`。原始日志只存本机。

私有 M0 IPC 使用 `character_list`、`conversation_create`、`conversation_history`、`submit`、`events`、`cancel` 及既有三个 workshop 方法。新增只读 `conversation_list(character_id, after?)` 按当前 owner 和角色分页，及 `conversation_status(character_id, conversation_id)` 返回角色/会话状态、历史序号和该作用域的执行中或待处理回合。恢复已归档会话时显示重新选择入口。跨平台契约继续保持 Proposed。

本机控速短测、连续 1802.919 秒常驻及退出清理见 [AVA-A3 验收报告](../../../docs/quality/avatar-a3-quick-chat-acceptance.md)。

## AVA-A4 快速切换与回执诊断

在 A3 的同一套本机环境中执行。以下两项只使用本次启动的 Host、Core、DSH、原生窗口与合成素材。输出目录由脚本新建。

```sh
A4_OUT="$(mktemp -d /tmp/a4-proof-XXXXXX)"
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
python3.12 -B -m unittest m0.tests.test_presentation
python3.12 -B spikes/avatar/pet/workshop_receipt_acceptance.py --dsh "$DSH" --output "$A4_OUT/rapid"
python3.12 -B spikes/avatar/pet/quick_chat_acceptance.py --dsh "$DSH" --output "$A4_OUT/full" --seconds 1800
```

快速夹具在旧 thinking 首帧赋图后、其 visual 回执送达前放行首个文本增量，经 Core 签发 speaking，再递交旧 visual。它还在旧 interrupted 已结算后丢弃响应，核对重试返回的原始确认时间，随后验证 Stop、已退休代次、第三次发送失败和在途退出。第二个原生窗口在回执通信中断时连续接收 16 个新命令，校验满队列、原租期到期、恢复与退出。快捷聊天长测另行验证切换会话、恢复、渲染器重启和常驻清理。

读 `receipts.jsonl` 或各 Renderer 的 `chat.jsonl`、`relaunch.jsonl` 时，用 Core epoch、generation、command_id、operation、turn_id 与累计 stages 对齐原生观察和响应。同一阶段的第几次发送由 attempt 标记。

| 指标 | 计数口径 |
| --- | --- |
| native_stages / send_attempts | 原生阶段条数 / 实际发出的投递尝试次数。通信重试只增加后者。 |
| core_ack_responses / correlated_stages | launcher 实际收到的确认响应数 / 直接确认的不同阶段数。重复确认另计 duplicate_ack_rows。 |
| core_rejections / retryable_failures / local_terminations | 按原因分别汇总 Core 拒绝、可重试故障和本地终止事件。判断投递完成时保留三类证据。 |
| stage_outcomes | 每个原生阶段归入一个结果。优先取直接确认、明确拒绝、本地终止。其余阶段只有在同一投递的后续确认链包含其完整前缀时才记 cumulative_only。缺少这些证据的阶段记 pending。 |
| pending_stages / unfinished_attempts | 缺结算证据的逻辑阶段 / 缺结果的发送尝试。任一非零，当前验收失败。 |

一次累计响应只计一次 Core 确认。新命令的完成不能覆盖旧命令的缺口。分析器还核对原生 trace 序号、丢失数、赋图和退出时的计时器。旧格式没有发送尝试与拒绝记录，以下命令按原始文件列出已观察到的确认和未确认阶段。

```sh
python3.12 -B spikes/avatar/pet/workshop_residency_report.py --historical-receipts \
  "$A3_EVIDENCE/accepted/chat.jsonl" "$A3_EVIDENCE/accepted/relaunch.jsonl"
```

历史与本轮实测对照见 [AVA-A4 验收报告](../../../docs/quality/avatar-a4-receipt-acceptance.md)。

## AVA-A5 原生记忆验收

使用 A3 的本机运行环境和锁定 DSH。短测驱动 AppKit 控件并用独立 Core 请求核验结果。常驻测量让记忆详情、快捷聊天和桌宠在同一 Renderer 中保持打开。输出目录位于仓库外。

```sh
A5_OUT="$(mktemp -d /tmp/a5-proof-XXXXXX)"
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
python3.12 -B spikes/avatar/pet/memory_acceptance.py --dsh "$DSH" --output "$A5_OUT/functional"
python3.12 -B spikes/avatar/pet/memory_acceptance.py --dsh "$DSH" --output "$A5_OUT/resident" --seconds 1800
```

专项范围、进程清理和最终提交的证据索引见[原生记忆验收报告](../../../docs/quality/avatar-a5-memory-acceptance.md)。

## AVA-A6 本机认知预览

在已有的角色和会话中打开快捷聊天。窗口上方会显示 Core 报告的当前模式。要让桌宠启动带统一认知预览的 Host，准备已配置的私有状态目录、锁定 DSH 和正在监听的本机合成 Provider，执行以下命令。

```sh
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
python3.12 -B spikes/avatar/pet_window.py --state "$PET_STATE" --core-state "$CORE_STATE" \
  --start-host dsh --node "$(command -v node)" --dsh "$DSH" --provider-port "$PORT" \
  --cognitive-context-preview
```

连接既有 Host 时只需指定其 `--core-state` 和桌宠的 `--state`。模式由启动该 Host 的进程决定。统一预览沿用 M1.4 的身份、历史、记忆、人格、关系、情绪过滤与预算。

1. 在会话一发送“我的工作日是周一”，打开 **角色记忆**，选中已提交消息，提取并接受候选。
2. 在同一角色下点 **新建会话**，发送 `cognitive:workday-1 我的工作日是哪天？`。本机合成 Provider 按它收到的 Memory 区块回复。
3. 在聊天历史下方选择该回合，点 **查看回合记忆依据**。可查看当时模式、获准记忆的精确版本、内容、来源会话编号和消息序号。点开时会重新核验当前权限。
4. 在 **角色记忆** 中保存“工作日：周二”，再发起新回合。新回合可使用 v2，旧回合仍标示当时的 v1 和已更新状态。停止使用后，新回合排除该条目。

```sh
A6_OUT="$(mktemp -d /tmp/a6-proof-XXXXXX)"
caffeinate -di python3.12 -B spikes/avatar/pet/context_preview_acceptance.py --dsh "$DSH" --output "$A6_OUT/functional"
caffeinate -di python3.12 -B spikes/avatar/pet/context_preview_residency.py --dsh "$DSH" --output "$A6_OUT/resident"
```

[原生、Core 和 Provider 的核对方法](../../../docs/quality/avatar-a6-context-preview-acceptance.md)

## AVA-A7 文字服务

使用 `--start-host live` 启动绑定明确接收方的 Host。快捷聊天显示 Core 的实际服务、模型及当前连接状态；已提交回合可查看当时接收方。启动、离线检查、停用及两轮试运行见[AVA-A7 配置与验收](../../../docs/quality/avatar-a7-live-dialogue-acceptance.md)。

## AVA-A8 流式正文

窗口每次刷新最多读取一次正在生成的正文。即使跳过多次刷新，下一次也可以直接显示到最新水位。关闭聊天窗口会停止轮询，重开窗口或重启桌宠可从原绑定继续查看，已完成的回复由 Core 历史呈现。取消、切换回合、归档和上下文失效会撤下临时正文。

锁定 DSH 在发送片段前保留当前 attempt 的前 8,000 个 Unicode 码点。窗口以 UTF-16 单元核对水位及可见文本前缀。只读恢复沿用原回合，临时正文保存在内存中。复现命令、逐次文本摘要和传输压力记录见 [A8 验收](../../../docs/quality/avatar-a8-stream-continuity-acceptance.md)。

## AVA-A9 真实文字路由使用获准角色记忆

当 `live-route.json` 的 `data_categories` 显式加入 `approved_character_memory`（模板 `m0/live-memory-route.example.json`）并经离线 `route-check` 确认新 `grant` 后，`--start-host live` 允许当前接收方在同角色会话中使用至多五条相关、已审核且当前有效的角色记忆。原 A7 三类配置不会因本机存在已接受记忆而自动开启外发。

快捷聊天顶部显示当前连接的实际模式、服务／模型与“角色记忆已启用 / 待启用 / 未启用”状态；点击 **查看回合记忆依据** 可读取所选回合持久绑定的实际接收方、是否启用／纳入角色记忆、当时版本、来源位置与当前有效性。纠正为 v2 后旧回合显示“当时 v1 · 已更新，此版本已失效”；点 **停止使用**、关闭角色记忆或更换接收方后撤下旧依据的正文和来源，同时保留旧回合当时的模式与接收方事实。本机合成验收、连续可见常驻及“本机准备 → 获准后三次有限试航”入口见 [AVA-A9 配置与验收](../../../docs/quality/avatar-a9-live-memory-acceptance.md)。

## AVA-A10 原生角色资料

连接 Core 后打开快捷聊天，点击 **新建角色…**，填写名称、简介和语言。保存成功后，角色选择框会选中 Core 返回的角色。点击 **新建会话** 即可聊天。同名角色在选择框中附带各自的 ID。

选中一个角色后点击 **编辑资料…**。资料窗口支持中文组字、简介换行及 ⌘S 保存。只选择角色或编辑资料时，聊天历史仍属于当前绑定的会话。版本冲突时，窗口保留输入并显示 Core 当前资料。选择 **采用当前资料** 可放弃草稿，也可选择 **基于当前版本继续编辑**，核对后再保存。

如果连接中断，**恢复保存结果** 会用原请求键核对已派发的操作。关闭后重开同一角色的编辑窗口，或重开 **新建角色…**，可恢复对应的草稿和未决请求。[本机验证与证据](../../../docs/quality/avatar-a10-character-editor-acceptance.md)

## AVA-A11 角色人格

在快捷聊天选中角色，点 **角色人格…**。新建角色尚无会话时也可打开。**当前人格** 按字段编辑值与适用场景，⌘S 保存。**成长建议 → 选择记忆** 列出角色本人的有效记忆，选中后可检查版本与来源，再点 **允许此版本用于成长评估**。打开建议核对变更前后及理由，可保存编辑并保留待审、接受或拒绝。

**版本与控制** 可翻页查看历史和控制记录。选择版本预览有效字段与差异后，再确认回滚。锁定限制候选的编辑和接受，暂停只约束自动提交。断连重开会恢复同一目标的原操作；遇到版本竞争时先核对权威内容。[操作、恢复与本机上下文取证](../../../docs/quality/avatar-a11-persona-review-acceptance.md)

## AVA-A12 快捷聊天的人格依据

打开 **角色人格…** 保存字段，或从成长建议接受角色本人的有效记忆版本。真实文字连接按本机独立授权的 Memory、Persona 类别组装上下文。选择聊天回合并点 **查看回合人格依据**，可核对当时接收方、当时版本、选中字段、适用场景和手动或成长来源。变更来源资格后再查看，原先有效的其他字段仍可读。[配置、停用与本机复现](../../../docs/quality/avatar-a12-live-persona-acceptance.md)

## AVA-A13 管理角色

从桌宠打开 **快捷聊天 → 管理角色…**。在 **在用** 或 **已归档** 中按名称和完整 ID 选择目标。**下一页** 继续读取当前筛选，**刷新** 返回第一页。管理窗可以在没有会话时使用。

- **复制基本资料…** 显示源资料及版本，填写新名称后确认。副本拥有新的身份、Actor 和空白人格。回到快捷聊天，选择 **新建会话** 或从已有会话点 **绑定**。
- **归档…** 保留当前聊天和草稿，停止发送、排队回合及失效的自动跟随。**已归档 → 核对资料…** 可核对未确认的资料保存。
- **已归档 → 恢复…** 沿用原身份和原会话 ID。手动人格按当前规则有效。旧许可的记忆及其派生人格保留领域记录，新回合重新校验其资格。之前单独归档的会话仍为已归档。

断连后重开管理窗可用原请求核对回执。窗口随后显示当前资料，其他客户端已经完成的编辑或恢复会反映在这里。[复现与本机证据](../../../docs/quality/avatar-a13-character-lifecycle-acceptance.md)

## 从快捷聊天配置当前 Host 的文字服务

在私有状态目录启动 `--adapter live` 的 Host，并指定本机 Node 和项目固定的 DSH。可从空目录启动。CLI 通过启动环境向 Host 提供凭据，引用名称须符合 `AETHERIA_[A-Z0-9_]{1,60}_KEY`。修改启动环境后需重新启动 Host。Renderer 只使用 Host 返回的引用名称与可用性。

打开桌宠的 **快捷聊天 → 文字服务…**。即使尚未创建角色也可打开。填写服务名、Messages base URL、模型及凭据引用，分别选择已批准记忆和已批准人格，填写调用次数及单次输出上限。新草稿的两项投影默认关闭。

1. **保存草稿** 将非密钥字段写入 Renderer 私有目录，再次打开可继续编辑。上方“当前应用的文字服务”显示 Host 实际配置。
2. **离线核对** 显示实际 POST 地址、数据类别、模型、凭据可用性和额度。基础数据包括当前输入、角色身份与近期对话。核对后改动字段须重新核对。
3. **启用或应用修改** 在当前 Host 上撤销旧队列和正在生成的回复，等待旧 DSH 退出并加载所核对的配置。窗口分别显示原操作回执和当前状态。可用 **读取当前状态** 更新外部修改及最新用量。看到本机 DSH 就绪后，可绑定角色和会话并显式发送聊天，供应商鉴权结果来自实际对话。
4. **停用文字服务** 后仍可查看已提交历史、管理角色、记忆及人格。取消单次回复和暂停桌宠动作继续使用各自的控件。

Messages 地址在 base URL 末尾添加 `/v1/messages`，已有末段 `/v1` 时只添加 `/messages`。相同配置的 grant 共用持久额度，启停、重启、切回旧接收方及历史请求重放都沿用已用次数。准入后取消或失败同样计数。修改接收方、模型、类别或额度需要新的离线核对。mock、dsh 及旧 Host 可从窗口查看当前模式。

## AVA-A15 管理会话

打开「快捷聊天」并选择角色，再点「管理会话…」。可按页切换在用及已归档会话，查看创建时间和稳定 ID。标题可重名，留空时显示原来的「会话 N」。管理窗新建会选中新会话，点「绑定到快捷聊天」后才用于聊天和桌宠跟随。快捷聊天里的「新建会话」会直接创建并绑定。断连或绑定失败后，用「继续新建」恢复原结果。

「查看历史」分页显示已持久记录。继续翻页使用同一水位，刷新历史获取更新的快照。会话归档保留原草稿与历史，停用发送并撤销其排队回复。恢复沿用原 ID。角色归档时，先在「管理角色」恢复角色。已审核记忆与人格的使用继续遵守各自权限，停用记忆可在「角色记忆」操作。

老版本 Core 会提示升级才能使用管理和可靠新建。本机专项与复现见 [A15 验收报告](../../../docs/quality/avatar-a15-conversation-manager-acceptance.md)。

[#148 工作装合书至空手原生样本 R01](https://github.com/lgw2023/U-AETHERIA/issues/148) 使用独立十四源样本，显式 Play 从 WP01 开始，2820 ms 后回 W01。见[制包、构建及本机验收命令](../../../docs/art-direction/prompts/qiguang-work-close-putdown-native-local-codex-2026-11-29.md)和[原件实窗记录](../../../docs/quality/qiguang-work-close-putdown-native-r01-2026-11-29.md)。

## 栖光静态外观绑定 R01

在本机现有桌宠入口启动，`PET_UI` 与 `CORE_STATE` 指向私有、可重复使用的资料目录。首次验收使用新的隔离目录，已有隔离 Host 可省略 `--start-host mock`。已有角色可加 `--character "$CHARACTER_ID"`，也可在「快捷聊天」选择该角色和会话后连接。

```sh
python3.12 -B spikes/avatar/pet_window.py --state "$PET_UI" --core-state "$CORE_STATE" \
  --start-host mock --install-base "$C03/sample.json" --install-work "$JOINED/sample.json"
```

右键桌宠或打开菜单栏鱼形图标，在「栖光外观」选择预览或应用。预览可取消。当前使用由 Core 保存，缺少动作时保持静态。重开使用相同资料目录和角色，已安装原件可独立恢复。也可从「安装或修复」选取对应的已验原件 sample.json。Core 使用 `core.sqlite` 的 `pet_outfits` 表；客户端安装路径与兼容规则见[资源定义](../../../docs/specifications/asset-pipeline.md)。本切片适用于默认 DeepSeek 入口连接真实 Character 的 macOS Web 后端原生静态层。

原件复验用 `python3.12 -B spikes/avatar/pet/static_outfit_faults.py --base "$C03/sample.json" --work "$JOINED/sample.json" --output "$NEW_FAULT_DIR"`。实窗往返与连续常驻用 `static_outfit_acceptance.py` 的同名参数并加 `--resident`。各次使用新的仓库外输出目录及独立 mock Host。截图仅指定本进程报告的桌宠窗口号。专项范围和结果见[阶段记录](../../../docs/quality/qiguang-local-binding-r01.md)。

## 已绑定工作装的「合书至空手」

先在「栖光外观」应用工作装 W01。选「安装或修复『合书至空手』」并打开已验十四源样本的 `sample.json`。也可在上面的启动命令追加 `--install-work-motion "$JOINED/sample.json"`。右键桌宠或打开菜单栏鱼形图标，选择「栖光外观」中的播放或停止。再次播放从头开始。暂停动作、减少动态、窗口隐藏／遮挡／最小化、换装和退出都会结束本轮。恢复可见、重开应用和重连 Core 后显示最后成功的静态衣装。未安装可选包时可照常使用 W01。

原件专项在仓库外复制旧版已成功绑定 W01 的隔离资料。用 `swiftc -parse-as-library -O spikes/avatar/tests/PetMotionRecording.swift -o "$RECORDER"` 构建自有窗口录像助手，然后运行 `python3 -B spikes/avatar/pet/work_motion_acceptance.py --seed "$W01_SEED" --sample "$JOINED/sample.json" --recorder "$RECORDER" --output "$NEW_OUTPUT"`。录像使用 ScreenCaptureKit 的单窗口录制（macOS 15+）。普通菜单另从无探针的启动入口检查。[阶段记录](../../../docs/quality/qiguang-pet-work-motion-r01.md)

## 已绑定基础装的「取书、阅读、放书」

右键桌宠或点菜单栏鱼形图标，打开「栖光外观」，先选「应用 基础装 E02」。待菜单显示「当前使用 · 基础装 E02」，选「安装或修复「取书、阅读、放书」」，打开已验 C03 全样本的 `sample.json`。也可在上述启动命令加 `--install-base-motion "$C03/sample.json"`。选择播放即可从 P00 开始一轮 8360 ms 的完整动作。再次点播放会从头开始。选择停止会立即回到 E02。退出、恢复窗口或重新允许动态后，角色保持静态。

同一资料目录可同时保留两套静态衣装和两个动作包。应用 W01 后，其「合书至空手」仍使用已安装的工作装包。原件专项复用前述单窗口录像助手，输入为带 #155 工作装动作包的隔离 W01 资料。运行 `python3 -B spikes/avatar/pet/base_motion_acceptance.py --seed "$W01_SEED" --sample "$C03/sample.json" --recorder "$RECORDER" --output "$NEW_OUTPUT"`。[本机阶段记录](../../../docs/quality/qiguang-pet-base-motion-r01.md)

### 已绑定基础装的全身八表情

在「栖光外观」应用基础装，等「当前使用」显示基础装 E02，再选「安装或修复全身八表情」并打开已验 C03 原件样本的 `sample.json`。同一菜单提供自然微笑、平静、惊讶、害羞、鼓腮、闭眼轻笑、认真和委屈。实际绘制成功后，「手动表情」显示当前选择。选「平静」或「恢复平静」可回到已确认的 E02。

| 操作 | 窗口行为 |
| --- | --- |
| 连续改选 | 准备中保留上一成功表情，成功后替换；失败保旧，过期回调丢弃。 |
| 动作中改选 | 结束动作并回 E02，然后准备所选表情。失败停在 E02。 |
| 表情保持或准备中播放 | 合法 Play 清除临时图源，使用 E02 准备动作。完成、停止或准备失败时显示 E02。停止只处理活动动作。 |
| 暂停动作或减少动态 | 活动动作停止，仍可静态改选或保持。 |
| 隐藏、遮挡、最小化 | 结束手选与候选，重新可见时显示已确认入口。 |
| 在桌宠中预览或应用衣装 | 清除临时表情，取消或失败回已确认入口。预览或换装待确认时拒绝表情指令。 |
| 纯安装、修复或管理窗独立预览 | 桌宠保持当前表现和模式。 |
| 角色、租期、绑定变化或重开 | 丢弃旧作用域，恢复当前成功衣装入口。工作装使用 W01。 |

手选仅在当前有效窗口内保持。Core 保存衣装入口；角色的情绪和会话表达另由各自功能处理。完整原件、实窗往返和故障专项可在仓库根运行，使用上一轮隔离的双动作资料副本：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:spikes/avatar:spikes/avatar/pet \
  python3 spikes/avatar/pet/base_expression_acceptance.py \
  --seed "$DUAL_SEED" --sample "$C03/sample.json" --output "$NEW_EVIDENCE"
```

### 栖光衣装会话跟随

在默认桌宠入口绑定真实 Core 角色和会话，应用基础装并安装已验的全身八表情包。右键角色或点菜单栏图标，选择「恢复自动表现」，打开「自动表情」。通过「快捷聊天…」发送消息，首段文字前显示认真，流式回复时显示自然微笑，结束后恢复平静。

选择「栖光外观」中的手动表情、动作、恢复平静、预览或应用衣装会接管窗口。动作结束后仍保持手动。再次选择「恢复自动表现」即可查看当前回合。模式保存在私有窗口资料中，升级后首次启用仍需用户选择。恢复平静采用当前衣装入口（基础装 E02、工作装 W01），暂停动作会暂停跟随，减少动态允许静态跟随。资源修复后可直接恢复自动。

使用本地 DSH 和受控 loopback Provider 运行专项。输入沿用双动作种子及已验 C03 样本。

```sh
PYTHONPATH=.:spikes/avatar:spikes/avatar/pet python3.12 -B spikes/avatar/pet/state_follow_acceptance.py \
  --seed "$DUAL_SEED" --sample "$C03/sample.json" --dsh "$DSH" --output "$NEW_OUTPUT" --seconds 1800
```

## 栖光原生外观管理窗口 R01

在默认 macOS 桌宠中，右键桌宠或点菜单栏鱼形图标，选择 **栖光外观 → 外观管理…**。重复打开会置前同一个窗口。首次使用可先浏览本机衣装。已连接 Core 时点「绑定角色与会话…」进入快捷聊天选定目标。窗口顶部显示角色、会话与连接情况，身份行的帮助文字提供完整 ID。

### 默认 DeepSeek 外观管理

同一普通签名应用的三套形象、操作回执、常驻记录与剩余独立专项汇总见 [macOS 外观与交互 R01](../../../docs/quality/macos-avatar-integrated-r01.md)。

在右键或鱼形菜单选择 **栖光外观 → 外观管理… → 默认形象（DeepSeek）**。点 **安装或修复默认资源…**，选择已有的 2026-11-24 八模型精选 ZIP。出现 **磁盘资源就绪** 后，使用桌宠的 **退出应用**，再打开同一份应用。仅关闭外观管理窗会保留本次运行的画面。角色未绑定、Core 断连或仅显示缺图占位时也可安装。

启动器优先从当前 UI 私有资料的 `deepseek-originals/` 读入已登记原件。首次安装前使用构建配置中的外部精选目录，开发环境使用既有 PACK。私有安装受损时，打开 **资源详情… → 检查资源** 查看原件、索引和安装记录，再选择同一精选 ZIP 修复。健康文件保留原身份。最新安装回执位于 UI 资料的 `deepseek-install-receipt.json`。安装期间可继续使用已加载的表情、动作、预览和轻触。

打开「外观管理」会选中桌宠当前使用的卡片。点「默认形象（DeepSeek）」可查看本机精选素材的可用状态。「窗口预览」从蓝发鲸鱼娘的全身待机开始。八种半身表情中，「平静」也会显示半身。四向行走、休闲吃饭与工作各播一遍；「等待确认」和半身表情保持到下次选择。点 **停止／恢复全身待机** 回到站立原图。减少动态时仍可看待机、表情和等待姿势。

从任一预览画面点 **应用默认形象**，实际桌宠都从全身待机进入。看到顶部「桌宠当前使用」更新后，可在 **在桌宠上使用** 区域手选、播放或恢复全身待机。动作播完仍保持手动，点 **恢复自动表现** 可继续跟随当前会话。尚未绑定时也可手动操作当前默认桌宠。切卡只改变浏览目标，管理窗隐藏、最小化或关闭后不会自动续播。

### 栖光卡片

在 **窗口预览** 中，选衣装卡片就会显示基础装 E02 平静或工作装 W01 空手。点「预览」表情按钮或「预览播放动作」在本窗查看已安装的全身原件。再次播放从第一相位开始，停止或播完回到所选衣装的中性图。尺寸按钮切换 186×248 pt 和 372×496 pt，背景按钮切换浅色和深色，播放进度继续。未绑定角色、Core 断连或正在使用 DeepSeek 时都可以浏览。

**在桌宠上使用** 区域控制实际桌宠。**在桌宠中预览** 会临时接管实际桌宠，**取消预览或应用** 回到成功衣装。点 **应用衣装** 后，待桌宠可见绘制且 Core 确认，顶部的「当前使用」才会改变。缺件或损坏时点对应的 **安装或修复…**，选取该衣装已验证的原件 `sample.json`。

应用基础装后可选全身八表情、恢复平静，或播放取书、阅读、放书。工作装可手选平静、自然微笑、认真，也可播放合书至空手。再次播放从头开始，停止或播完回到静态入口。**恢复自动表现** 会读取当前会话，「表现模式」说明当前是否正在跟随。关闭管理窗会撤销它仍持有的预览或待提交应用，已经生效的手选表情和动作继续由桌宠管理。窗口可缩放、滚动，也可用 Tab 和 Shift-Tab 移动焦点。[专项与验收记录](../../../docs/quality/qiguang-appearance-manager-r01.md)

### 工作装三表情与会话静态跟随

在「外观管理…」选工作装，点 **安装或修复整套资源…**，选择完整工作装 ZIP 或顶层 `sample.json`。管理窗内的 **窗口预览** 可独立查看平静、自然微笑和认真，切换舞台尺寸或背景。使用 **应用衣装** 后，桌宠先显示 W01，「当前使用」随首帧确认更新。在 **在桌宠上使用** 区域或实际桌宠菜单选表情，点 **恢复平静** 回到 W01。

新资料和旧工作装资料首次都使用手动 W01。绑定角色和会话后，点 **恢复自动表现**，桌宠会在等待（含排队、取消中）时显示 W01，思考时显示工作装 E07，回复时显示工作装 E01，回合结束或失联时回到 W01。重开后按已保存的衣装模式读取当前会话。基础装旧自动设置仍有效。手选、实际桌宠预览、播放动作或换装会切为手动，停止或播完后保持手动。整套安装和管理窗独立预览可在跟随期间使用。减少动态仍允许静态跟随，暂停表现沿用窗口原有规则。

### 返回默认 DeepSeek 形象

在「栖光外观」菜单或「外观管理…」窗口点 **返回默认形象（DeepSeek）**。桌宠在原位置显示 DeepSeek 站立待机。等「当前使用」变为「默认形象（DeepSeek）」即可关闭管理窗。两套衣装、动作和各自的表情包保留在资料目录，再点 **应用衣装** 即可换回。「恢复平静」回到当前衣装的 E02 或 W01，「重试恢复」重新连接当前绑定，「恢复自动表现」让当前窗口跟随当前会话。

同角色的其他桌宠也会在管理窗关闭时同步成功选择。返回后各窗口先保持手动待机。已成功返回的资料重开时沿用已保存的模式。缺少默认图源时，窗口提示素材缺失。[本机验收](../../../docs/quality/qiguang-default-return-r01.md)

### 整套安装与修复

在「外观管理…」选 **基础装 E02** 或 **工作装 W01**，点击 **安装或修复整套资源…**。选择一次对应衣装的完整样本 ZIP，或打开样本目录中的顶层 `sample.json`。完整工作装从顶层同时核验动作和三表情。

| 所选衣装 | 选择的样本 | 安装内容 |
| --- | --- | --- |
| 基础装 | C03 完整样本 | E02 静态衣装、全身八表情、32 相位取书阅读放书（8360 ms） |
| 工作装 | 完整工作装顶层样本（16 张） | W01 静态衣装、三表情、14 相位合书至空手（2820 ms） |
| 工作装 | 合书至空手十四源样本 | W01 静态衣装、14 相位合书至空手（2820 ms） |

窗口在按钮下方显示任务实际衣装、当前阶段和组件结果。看到「资源已就绪」后，绑定角色并按 **应用衣装**，再选择表情、播放动作或恢复自动。管理窗已打开时，即使尚未绑定角色或 Core 断连，也可以导入到本机 UI 资料。安装期间可继续操作桌宠和切换卡片。

ZIP 可以直接包含样本，也可含一层外目录。包内仅保留样本文件和所需父目录，包括工作装声明的动作子样本。制作资料、并列样本、附带的 Finder 元数据或额外附件会被拒绝。ZIP 使用存储或 Deflate 压缩，上限为 64 MiB、64 个成员，单件 2 MiB，合计展开 64 MiB。任务完成后可在资源详情的技术信息中核对本次输入的文件名、字节数、完整摘要及包内入口。[样本和验收记录](../../../docs/quality/qiguang-sample-zip-r01.md)

健康组件会显示「已就绪，无需改动」。取消安装或关闭窗口时，准备中的任务停止，已开始发布的组件完成读回后停止。重开窗口可查看结果，重新选择同一样本即可补齐。

旧十四源样本可单独修复静态和动作，已装三表情继续可用。缺少三表情时，管理窗会显示该组件尚未就绪。

#### 在仓库外生成及验证完整工作装样本

`JOINED` 是已验十四源原件样本目录，`REVIEW` 是 #178 解包后的原画审阅根目录。`FULL` 指向仓库外的新目录。

```sh
python3 -B spikes/avatar/pet/qiguang_full_work_sample.py prepare --motion "$JOINED/sample.json" --review "$REVIEW" --output "$FULL"
python3 -B spikes/avatar/pet/qiguang_full_work_sample.py verify "$FULL/sample.json"
```

顶层登记三项工作装入口。`motion/sample.json` 和 `motion/images` 保留旧十四源格式，两张工作装表情位于 `expressions`。W01 直接引用动作子样本的同一文件。工作装静态跟随的 1800 秒专项沿用上面的命令，将 `--seed` 换为已绑定工作装 W01 的隔离种子，`--sample` 换为完整样本入口。[三图登记](../../../docs/art-direction/qiguang-work-expression-sources.json) · [实窗验收](../../../docs/quality/qiguang-pet-work-expressions-r01.md)

## AVA-A19 历史搜索

打开「快捷聊天…」，选择角色，进入「管理会话…」→「搜索历史…」。默认范围为当前角色的全部会话（含已归档）。输入关键词，按回车或点「搜索 / 刷新」。点「查看原文」可读前后文，「返回结果」恢复原页的位置。「在快捷聊天中定位」将命中消息带入聊天窗口。来自其他会话时，按钮会明确提示切换。已归档的会话可在管理窗恢复后重新搜索。[操作说明](../../../docs/ui-ux/screens/macos-chat.md#ava-a19-搜索历史) · [本机验收](../../../docs/quality/avatar-a19-history-search-acceptance.md)

### 资源详情与本机检查

在外观管理窗选一张卡，点 **资源详情…**。组件总览列出静态入口、表情和动作各自的状态、最近检查时间与修复入口。切卡会同步更新详情。**刷新详情** 比对文件身份，**检查资源** 在后台重新读取这张卡的登记文件。遇到「结果已过期」，等安装结束后再点一次检查。

点 **技术信息** 查看包 ID、版本、依赖、原件与安装文件大小、稳定内容摘要和实测文件 SHA-256。表情和动作 plist 的文件摘要可以随封装变化。**复制诊断摘要** 和 **导出诊断 JSON…** 使用屏幕上这次检查的结果。在保存面板中选择资料目录之外的位置，或点取消返回。

基础装缺件可用 **安装或修复整套资源…** 选择 C03 完整样本。工作装需要三表情时选择工作装完整样本。DeepSeek 分列启动时已加载的能力和磁盘状态，补回登记原件后重新启动桌宠才会加载。仅浏览和检查均可在未绑定角色或 Core 离线时使用。[本机验证记录](../../../docs/quality/appearance-resource-diagnostics-r01.md)

### 轻触反馈

轻点桌宠身上可见的图像，或在菜单栏鱼形图标、桌宠右键菜单中选 **轻触角色**。DeepSeek 显示半身自然微笑，栖光基础装和工作装各显示自己的 E01。微笑从实际绘制起显示约 1 秒。手选表情会恢复原图，自动模式会恢复当前有效的平静图。切换表情、播放动作、换装或收到新的会话状态时，新操作立即接管。当前已是微笑时保持原图。

菜单中的 **轻触反馈** 默认勾选，取消勾选后立即结束回应，选择保存在当前窗口的私有资料中。开启穿透后仍可从菜单轻触。减少动态时保留静态回应。暂停动作、加载衣装、桌宠预览、动作播放以及会话正在聆听、思考或说话时跳过。5 pt 起按拖动处理，移回起点也保持拖动。透明区域与图像留白不会触发。栖光缺少表情时，从 **外观管理 → 资源详情** 检查并安装或修复完整样本。

可在已有工作装 W01 成功绑定的隔离种子上复跑有限原生专项。先激活项目 Python，再在仓库根目录执行下面的命令。六个路径分别指向种子目录、工作装完整样本入口、基础装 C03 入口、固定 DSH、已验 DeepSeek 素材根和新的仓库外证据目录。

```sh
PYTHONPATH="$PWD:$PWD/m0:$PWD/spikes/avatar:$PWD/spikes/avatar/pet" \
python3 -B spikes/avatar/pet/touch_acceptance.py --seed "$SEED" --sample "$WORK_SAMPLE" \
  --base-sample "$BASE_SAMPLE" --dsh "$DSH" --art-pack "$ART" --output "$OUT"
```

普通应用的六条入口、控制竞争和签名另行留证。[本机质量报告](../../../docs/quality/native-pet-touch-r01.md)

## 原生桌宠显示与交互设置

右键桌宠或点菜单栏的鱼形图标，选「状态与设置…」。桌宠的应用菜单也可选「桌宠设置」（⌘,）。两个入口打开同一窗口。Tab 和 Shift-Tab 在可用控件间移动，空格切换选项，方向键调节宽度或角色不透明度。窗口缩小时可滚动；Escape、⌘W 或红色关闭按钮关闭设置。每次调整即时生效，若私有偏好写入失败，设置窗及鱼形菜单会提示。

「锁定位置」固定鼠标拖动，轻点图像仍可回应，右键仍可打开菜单。移动达到 5 pt 后，即使回到起点也按拖动处理。新资料和旧资料首次使用时均可自由拖动。宽度滑杆以逻辑点调节，目标范围 144–840 pt，窗口保持 3:4 并适配可用工作区。「移至下一显示器」在多屏时可用。「恢复默认位置与大小」将桌宠放回当前屏幕右下方的默认锚点，标准大小为 186 × 248 pt。

在「显示与位置」拖动「角色不透明度」即可实时预览。100% 是原来的显示效果，3% 只留很淡的轮廓。偏好保存在本机，换装和重启后沿用。想让桌宠淡一些又不挡点击，可以再勾选「点击穿透」。调节不透明度不会改变置顶、点击穿透或动画，也不会淡化聊天和设置窗口。点「恢复 100%」或从鱼形菜单选「恢复角色不透明度至 100%」可单独恢复原来的显示效果。

点击穿透时仍可操作设置窗，也可用鱼形菜单「显示并恢复交互」、Dock 图标或 ⌘⌥R 找回桌宠。恢复交互会保留位置锁定，可在设置中单独解除。「表现」分列本机与系统减少动态，显示两者和暂停选项共同决定的有效状态。自动表情控制可用表情；手动接管后，选择「恢复自动表现」才重新跟随会话。资源安装、修复和详细诊断见「外观管理…」。

## AVA-A21 本机主动陪伴

在「快捷聊天…」选择并绑定角色与会话。从桌宠菜单进入「主动陪伴…」，勾选启用、选择频率并保存。首次启用会显示本机时间、间隔和应用内状态的用途。勿扰支持跨午夜。设置提供暂停 1 小时、暂停 4 小时、提前恢复，以及取消勾选后保存停用。气泡标有「本机主动陪伴」，可查看理由、关闭或继续原会话。打开快捷聊天后由用户自行输入并发送。[操作说明](../../../docs/ui-ux/user-flows/proactive.md#ava-a21-本机实验) · [验证记录](../../../docs/quality/avatar-a21-proactive-companion-acceptance.md)

模型生成模式需要在「主动陪伴…」单独核对目标角色、Messages 地址、额外预算及发送字段，再点「授权并启用」。打开气泡的「查看原因」可核对触发原因及本次实际使用的人格类别。原窗口可暂停、停用或切回本机短句。[A22 操作说明](../../../docs/ui-ux/user-flows/proactive.md#ava-a22-模型生成短句)

### 根据电脑互动状态调整搭话

在「主动陪伴…」先启用当前角色的主动陪伴，再选择期限并点「根据电脑互动状态调整搭话」。这项本机实验读取登录会话距最近输入的粗粒度状态。持续无输入时会暂停普通搭话，恢复互动后的本机问候仍需等到原定的搭话机会。设置窗口显示原因和期限，气泡可以关闭，也可以继续原会话。

在同一窗口可暂停感知、重新授权、撤销角色用途或撤销整份资料的空闲采集。要重新使用原来的定时提示，点「关闭情境模式」。日常包和 QA 包都自带签名的 IdleState 组件，Launcher 核验摘要后从当前应用路径启动自有 Host。[完整操作](../../../docs/ui-ux/user-flows/proactive.md#ava-a23-电脑互动状态)
