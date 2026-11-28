# 本地 Codex 阶段任务 · ART-W04 WP07 闭书单侧撤托静态

2026-11-28 · [Issue #137](https://github.com/lgw2023/U-AETHERIA/issues/137) · [制作 brief](../qiguang-work-book-support-release-production-brief.md)。

本任务用于 WP07 最终交付包到场后的 macOS 验包、原画静态审阅及工程收尾。一次真实生成的首稿已选，主审与独立审阅均已实际查看三原件与全部 15 板，18 张 PNG 完整解码，原尺寸三格表 3/3 格逐 RGBA 相等。本机已按下列任务完成 34 对采集、4 条可信观察与生命周期验证，最终工程回执归 [PR #139](https://github.com/lgw2023/U-AETHERIA/pull/139)。实际来源、原件／ZIP 摘要与离线观察以[阶段 MD](../../quality/qiguang-work-book-support-release-c03-r01-2026-11-28.md)、[配对 JSON](../../quality/qiguang-work-book-support-release-c03-r01-2026-11-28.json)、Issue #137 和包内清单为准。前序 WP06 已通过的结果只作基线。

最终 ZIP 大小及 SHA-256 登记于 [Issue #137](https://github.com/lgw2023/U-AETHERIA/issues/137) 外部；本机先按该登记核验。包内 brief／任务只引用登记位置，不写入自身 ZIP 摘要。

## 可直接粘贴的简版

```text
继续 U-AETHERIA ART-W04 WP07 闭书单侧撤托静态的本机验包、原画审阅和工程收尾。先读最新 AGENTS.md、CONTRIBUTING.md、文档协调规则、本地检查说明、WP07 brief、本任务和阶段 MD/JSON，刷新 main、Issue #137 与本轮实际 Draft PR。接续 main@8118fd22327e5dde3fa0b4e117af478b8f4cff7d，tree82c275b3a3d9e81345685c5e00eaad6e4989518b；WP06 #134 / PR #135 已完成，保留 A15、并行 A16 #136、iOS #122 / PR #124 与其他主线更新。

WP07 只验支撑关系变化：左手握金脊独立承重，右掌和指尖从书底撤开且间隙可读；闭书保留 WP06 的正前路径、高度、体积和完整直立形态。W01 是衣装、身份、锚点及最终空手目标参照。后续放书采用源 y=1448 下沿画外通道，接触→离手→越界→收手各步仍待制待验；本轮不新增侧持待机或时序。

接收 qiguang-work-book-support-release-c03-r01-2026-11-28.zip，按 Issue #137 或公开阶段记录中的实际 bytes/SHA-256 验包，再核 CRC、逐件清单、来源绑定和全部 PNG 完整解码。新原件 qiguang-work-book-support-release-c03-wp07-release-raw.png 为1033627 bytes、SHA-256 cd9c62e489f2a6c6699c9b6d93adb60ae068fca2e7f4f701b219904fc74cfe14；仅一次真实调用，输入为WP06主编辑图及W01右前臂/腕饰/手部参考，首稿已选，主审及独立审阅均已完成，直接进行本机验收，不要求重生。WP06 为1017460 bytes、SHA-256 60bcad271a2fda43987d5c692a890102d9f6d96940c432ed0c39298b2c3106fa；W01 为1029511 bytes、SHA-256 050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb。两原件逐字节复用，三图均为完整1086×1448 RGBA8，不裁紧、平移对齐、重采样或重编码。

实际查看 WP06/WP07/W01 三原件和全部15板，原尺寸三格表按该顺序逐格RGBA相等。single计划34对真实PNG/UI JSON：WP07两档四底及浅底参考线10对，WP06→WP07→WP06和W01→WP07→W01各12对。8次切入有实际变化，8次返回全图零差。两档浅深底各真实点选WP06→WP07，另选W01，保存4条承重/撤托/衣装/锚点观察、可信事件、来源和画面索引，默认复用已有画面，额外补拍另计。

完成坏图后保留WP07来源与舞台像素、减少动态禁播、真实重载回空台、再导入后真实关页；记录URL创建/释放/存活、应用定时器、rAF、动画、页面错误和外部请求，真实系统开关与仿真分别注明。保留失败批次，不用模拟事件补称可信导入。

回写阶段MD/JSON、brief、导航和本轮Issue/PR，形成最终DCO提交后在当前Mac账户的独立干净检出完整运行 python3 scripts/local_checks.py。临时及证据父目录使用实际可写、空间足够的SSD仓库外目录，设置 REDOCLY_TELEMETRY=off、REDOCLY_SUPPRESS_NOTIFICATIONS=true。记录起止SHA/tree、平台、四组退出码、clean_commit、时长和summary摘要。全部必需项通过后核PR head、最新main及并行更新，按既有授权合并，再核实际合并树与最终受测树一致，之后关闭Issue #137。GitHub Actions保持关闭；本轮不新增1800秒常驻，不扩展四帧合书、原生或工作室接口。
```

## 1. 基线、必读与输入

必读：

- `AGENTS.md`、`CONTRIBUTING.md`、`docs/implementation/documentation-coordination.md`、`docs/delivery/ci-cd.md`。
- `spikes/avatar/art-preview/README.md`、[WP07 brief](../qiguang-work-book-support-release-production-brief.md)及本阶段 MD/JSON。
- [WP06 本机记录](../../quality/qiguang-work-book-lowering-c03-r01-2026-11-28.md)、[W01 本机记录](../../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)、[#135 最终工程回执](https://github.com/lgw2023/U-AETHERIA/pull/135)。
- [动作库中的工作装收尾](../motion-library.md#8-工作装合书撤托与下沿收尾)、基础装[接触](../qiguang-book-contact-production-brief.md)及[下沿](../qiguang-book-boundary-production-brief.md)，区分分镜依据和本轮执行结果。

起始基线 `8118fd22327e5dde3fa0b4e117af478b8f4cff7d` 的 tree 为 `82c275b3a3d9e81345685c5e00eaad6e4989518b`。前序 WP06 DCO head `d7bf90d4f35af27af72f205380446e26c1a7f3c4` 的 tree 与合并 tree 一致、最终四组为 0/0/0/0；该提交不是本轮新图的受测提交。开始、最终门禁前和合并前分别刷新最新 main、PR head，保留 A15、A16 #136、iOS #122 / PR #124 与其他并行成果。使用当前账户可写的独立检出，原工作树与已有证据保留。

| 用途 | 文件名 | bytes | SHA-256 |
|---|---|---:|---|
| WP06 撤托前支撑与书位 | `qiguang-work-book-lowering-c03-wp06-lower-raw.png` | 1,017,460 | `60bcad271a2fda43987d5c692a890102d9f6d96940c432ed0c39298b2c3106fa` |
| W01 衣装、锚点与最终空手目标 | `qiguang-work-outfit-c03-e02-w01-raw.png` | 1,029,511 | `050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb` |
| WP07 已选首稿 | `qiguang-work-book-support-release-c03-wp07-release-raw.png` | 1,033,627 | `cd9c62e489f2a6c6699c9b6d93adb60ae068fca2e7f4f701b219904fc74cfe14` |
| 本轮 ZIP | `qiguang-work-book-support-release-c03-r01-2026-11-28.zip` | 核对 Issue #137 或公开阶段报告的外部登记 | 核对同一外部登记 |

三图均须完整解码为 1086×1448 RGBA8。WP06/W01 逐字节复用，不要求重复交付已经具备的旧端点，但本包来源与实收身份必须可核验。WP07 一次真实调用的输入为 WP06 主编辑图及 W01 右前臂／腕饰／手部参考，首稿原字节保留；输入顺序、完整提示词、返回文件和选择理由按生成记录复核。

主审与独立审阅均看到右手松弛微屈撤开、右下书角金边完整、左指包脊成立，手形不同于 W01 摊掌。WP07 alpha≥128 包围盒为 `[141,76,946,1326]`，左／右靴底 1326／1325；相对 WP06 头高 2、左靴低 2、右靴低 1 源像素，相对 W01 头高 3、左靴低 3、右靴低 2。两档离线并排未见明显整身位移，右臂由弯臂到下伸的幅度明显，准确表示已撤托；未来正常速度再复核动态接缝，本轮不预设补图，本机仍按下文完成真实同台复核。

## 2. 验包、离线查看与测量

1. ZIP 和解包结果放仓库外。先核实际大小与 SHA-256，再核 CRC、每件大小／摘要、来源绑定和全部 PNG 完整解码。件数与 PNG 数按实收记录，不沿用 WP06 的 49/49、27 PNG 或十次候选数字。
2. 按包内 README 的实际参数运行测量、出板和完整验包工具，保存命令与退出码。重建派生板使用独立空目录，保留交付原件及已有失败日志。
3. 实际查看 WP06、WP07、W01 三原件及全部 **15 板**：原尺寸三格表 1、两档四底 8、两档浅底参考线 2、眉眼浅深底 2、手袖书浅深底 2。技术解码数量和目视数量分别记证。
4. 原尺寸三格表应为 3258×1448，按 WP06／WP07／W01 顺序把每个 1086×1448 格与对应 raw 逐 RGBA 比较，要求实际 **3/3 相等**。不以重新生成或肉眼近似代替像素核对。
5. 重点看左指与拇指是否真正握住金脊承重、右掌及指尖是否离开底角、书位／宽高／体积是否保持、撤手后书底和衣装是否连贯。两档均查看间隙是否可读，不仅查看放大局部。
6. 另用 W01 核对 E02、头脸、星饰、短袖、马甲、腰线、短裤、腿带和双靴；记录实际头顶／靴底差异、书体测量与目视判断。源图不裁切、重居中、镜像、平移归一化或重新编码。
7. WP07 只证明右手撤托、左手仍承重。W01 是最终目标，WP07→W01 静态切换不作为离手、越界或收手动画验收。

## 3. single 页面原画专项

| 场景 | 计划真实 PNG/UI JSON | 必需比较 |
|---|---:|---|
| WP07 两档四底及浅底参考线 | 10 对 | 新姿势、完整来源、透明边缘、手书关系与头脚 |
| WP06→WP07→WP06，两档浅深底各一轮 | 12 对 | 4 次切入有变化，4 次返回全图逐像素相同 |
| W01→WP07→W01，两档浅深底各一轮 | 12 对 | 4 次切入有变化，4 次返回全图逐像素相同 |

计划共 **34 对**。页面设为 186×248 / 372×496 CSS px、DPR 1、100% 缩放；保留整数外包围的原始截图。8 张四底静态关闭参考线，2 张浅底辅助对照开启参考线；往返按各自相同条件比较。UI JSON 由真实页面导出，单图源矩形应为 `[0,0,1086,1448]`，不改写字段使其迎合姿势标签。

在相同两档浅深底四个条件下，实际点选 WP06→WP07，另选 W01，保存 **4 条观察**及每次可信 click/change 等事件、已解码来源、复用画面索引。分别写清承重、右手间隙、书路／体积、衣装／锚点；默认复用 34 对已有画面。若需要补拍，PNG-only、PNG/UI JSON 配对和复用引用分开计数。失败批次单独归档，不混入正式实收数。

生命周期逐项取证：

- 成功导入与再次导入；来源记录和实际舞台对应。
- 从真实文件选择导入坏 PNG，解码失败后仍保留已确认 WP07 来源和舞台像素；保存错误前后来源与像素比较。可信事件与故障模拟分别标注。
- 手动减少动态和适用的系统偏好仿真禁播。若未切换真实系统开关，保持该项未验；页面隐藏仿真同样独立注明。
- **真实重载**回空台，重新导入后**真实关页**；分别记录 pagehide、Blob URL 创建／释放／存活、应用 timeout／interval、待执行 rAF、运行动画和页面／浏览器退出。
- 记录正式批次页面错误、外部请求及捕获失败；清理后的存活资源应为 0，创建／释放数量以本次实际记录为准，不套用 WP06 的 62/62 或 1/1。

## 4. 命令与最终 macOS 门禁

本任务需在当前 Mac 登录会话执行；云端／Linux 原画准备、源码检查或局部门禁不能替代本机原画与 AppKit 结果。临时目录、检出父目录和证据父目录应由当前账户可写并有足够空间，优先沿用实际可用的 SSD 安排。

在仓库根目录，用实际原件和新建／空证据目录执行静态捕获：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$WP07_ARTWORK_PNG" --output-dir "$WP07_STATIC_EVIDENCE" \
  --layout single --with-guides
```

完成专项后如实回写阶段 MD/JSON、brief、五份必要导航以及本轮 Issue／实际 PR。形成 DCO 提交后，在最终干净检出运行：

```sh
git diff --check
git diff --check origin/main...HEAD
python3 -B spikes/avatar/public_guard.py
TMPDIR="$WP07_TEMP_PARENT" \
  REDOCLY_TELEMETRY=off REDOCLY_SUPPRESS_NOTIFICATIONS=true \
  python3 scripts/local_checks.py --output-parent "$WP07_CHECK_EVIDENCE"
```

记录实际起止 SHA/tree、工作树状态、平台及工具版本、`contracts / synthetic / art-preview / native-workshop` 四组退出码、`clean_commit`、实际时长和 `summary.json` SHA-256。保留所有失败及重试回执；修复后在最终同一干净提交完整重跑，不拼接局部通过，不以旧阶段门禁代替本轮。

全部必需项通过后，重新核对远端 PR head 正是最终受测 DCO head，处理最新 main 的并行更新。按既有授权合并后获取**实际 merge SHA 与 tree**，确认合并树与最终受测树逐文件一致，再把 Issue #137 关闭为 Completed。若最终门禁后提交内容改变，重新绑定最终干净提交执行门禁；若并行 main 造成合并树变化，先整合并验证该结果。

GitHub Actions 保持关闭。四帧 work-closing、1200 ms 节拍、W06 schema、原生／工作室接口、生产 Binding 各维持原范围。本轮不新增 1800 秒常驻；正常速度放书、真实系统减少动态、物理 2× 与 iPhone 各自专项。

## 5. 回报格式

回报实际受验 SHA/tree、当前 PR head、平台；三原件和 ZIP 的实测大小／摘要、CRC／清单／完整解码；生成与筛选实情；15 板实际查看数、34 对实收数、8 次切入／返回比较、4 条可信观察；左手承重、右手撤托、书体、衣装和头脚结论；坏图、减少动态、真实重载和真实关页的创建／释放／归零结果；页面错误、外部请求及失败批次；最终四组、`clean_commit`、summary 摘要、合并树和 Issue 状态。

原图、板图、截图、事件和机器日志留仓库外，仓库只登记脱敏报告和证据索引。未执行项保持待验；本轮静态完成不自动改变后续工作装放书各步、生产绑定或平台专项的状态。
