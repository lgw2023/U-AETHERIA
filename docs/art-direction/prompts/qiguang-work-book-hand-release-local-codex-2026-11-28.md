# 本地 Codex 阶段任务 · ART-W04 WP08 闭书最后离手初段静态

2026-11-28 · [Issue #140](https://github.com/lgw2023/U-AETHERIA/issues/140) · [制作 brief](../qiguang-work-book-hand-release-production-brief.md)。

本任务用于 WP08 最终交付包到场后的 macOS 验包、原画静态审阅及工程收尾。本次三次真实生成后，第三稿经主审和独立离线审阅选定；三原件及全部 15 板均已实看，20 PNG 完整解码、原尺寸三格 3/3 逐 RGBA 相等，以下保留收包时的任务与操作步骤。本机实收 34 对，8 次返回全图零差，4 条可信观察及生命周期通过。最终工程回执见 [PR #141](https://github.com/lgw2023/U-AETHERIA/pull/141)。实际来源、生成追溯、原件／ZIP 摘要、离线观察和最新状态以[阶段 MD](../../quality/qiguang-work-book-hand-release-c03-r01-2026-11-28.md)、[配对 JSON](../../quality/qiguang-work-book-hand-release-c03-r01-2026-11-28.json)、Issue #140 和包内清单为准。WP07 已通过的结果作为前序基线。

最终 ZIP 大小及 SHA-256 登记于 [Issue #140](https://github.com/lgw2023/U-AETHERIA/issues/140) 或公开阶段报告外部；本机先按该登记核验。包内 brief／任务只引用登记位置，不写入自身 ZIP 摘要。本轮实际 PR 以 Issue 中关联的 Draft PR 为准，不预设编号。

## 可直接粘贴的简版

```text
继续 U-AETHERIA ART-W04 WP08 闭书最后离手初段静态的本机验包、原画审阅和工程收尾。先读最新 AGENTS.md、CONTRIBUTING.md、文档协调规则、本地检查说明、WP08 brief、本任务和阶段 MD/JSON，刷新 main、Issue #140 与本轮实际 Draft PR。接续 main@89bbb7ec2aeb6faabddfdb65037b1ee1ee93e5ed，tree6703eba578f19a94acbfc7dd3f0280759348c81a；WP07 #137 / PR #139 已完成，最终DCO提交6d5a57e0a98b2259407d0aa59c801f11b9972d03的tree与实际合并树相同。保留八张已验收工作装静态、A15、并行A16 #136 / PR #138、iOS #122 / PR #124及其他主线更新。

WP08只验最后接触解除和初始下移的一张静态：左指与拇指全部离开金脊，右手延续已撤托关系；闭书完整直立、保持体积和正前路径，仍遮腰带中扣，左肘仍弯，书尚未跨到腿前低位。W01用于衣装、身份、锚点和最终空手目标。后续下沿y=1448越界、收手和正常速度播放继续各自制作验收，不把静态切换写成连续动画通过。

接收 qiguang-work-book-hand-release-c03-r01-2026-11-28.zip，先按#140外部登记核实际bytes/SHA-256，再核CRC、逐件清单、来源绑定及所有PNG完整解码。新原件 qiguang-work-book-hand-release-c03-wp08-release-raw.png 为1053115 bytes，SHA-256 4e8d3056b13bd78527d3045720f86c334370a17771f57a6315ff61d1a69bbf22。本次三次真实调用，前两稿因书过早降至腿前、左臂撤幅过大未选；第三次仅输入WP07，选第三稿，三次prompt/input/output追溯都保留。WP07为1033627 bytes、SHA-256 cd9c62e489f2a6c6699c9b6d93adb60ae068fca2e7f4f701b219904fc74cfe14；W01为1029511 bytes、SHA-256 050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb。两旧raw逐字节复用，W01不是第三次生成工具输入。三图按完整1086×1448 RGBA8验收，不裁紧、平移对齐、重采样或重编码。

主审与独立审阅均已实际查看WP07/WP08/W01三原件和全部15板，20PNG完整解码、原尺寸三格3/3逐RGBA相等。本机按实收再次验包及实看；20PNG为3raw+15板+2未选输出，件数与各项结果以本次实际记录为准。single计划34对真实PNG/UI JSON：WP08两档四底及浅底参考线10对，WP07→WP08→WP07和W01→WP08→W01各12对。要求8次切入有变化，8次返回全图零差。两档浅深底各真实点选WP07→WP08，另选W01，保存4条离手/初始下移/衣装/锚点观察、可信事件、来源和画面索引，默认复用已有画面，额外补拍分别计数。

完成坏图后保留WP08来源及舞台像素、减少动态禁播、真实重载回空台、再导入后真实关页；记录URL创建/释放/存活、应用定时器、rAF、动画、页面错误和外部请求，以本轮实测为准。真实系统开关与仿真分别注明。保留失败批次，不用模拟事件补称可信导入。

如实回写阶段MD/JSON、brief、导航与本轮Issue/PR，形成最终DCO提交后，在当前Mac账户的独立干净检出完整运行 python3 scripts/local_checks.py。临时、检出和证据父目录使用实际可写、空间足够的SSD仓库外目录，设置 REDOCLY_TELEMETRY=off、REDOCLY_SUPPRESS_NOTIFICATIONS=true。记录起止SHA/tree、平台、四组退出码、clean_commit、时长和summary摘要。全部必需项通过后核PR head、最新main及并行更新，按既有授权合并，再核实际合并树与最终受测树一致，之后关闭Issue #140。GitHub Actions保持关闭；本轮不新增1800秒常驻，不扩展四帧合书、原生或工作室接口。
```

## 1. 基线、必读与输入

必读：

- `AGENTS.md`、`CONTRIBUTING.md`、`docs/implementation/documentation-coordination.md`、`docs/delivery/ci-cd.md`。
- `spikes/avatar/art-preview/README.md`、[WP08 brief](../qiguang-work-book-hand-release-production-brief.md)及本阶段 MD/JSON。
- [WP07 本机记录](../../quality/qiguang-work-book-support-release-c03-r01-2026-11-28.md)、[W01 本机记录](../../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)、[#139 最终工程回执](https://github.com/lgw2023/U-AETHERIA/pull/139)。
- [动作库中的工作装收尾](../motion-library.md#8-工作装合书撤托与下沿收尾)、基础装[接触](../qiguang-book-contact-production-brief.md)及[下沿](../qiguang-book-boundary-production-brief.md)，区分分镜依据与本轮执行结果。

起始基线 `89bbb7ec2aeb6faabddfdb65037b1ee1ee93e5ed` 的 tree 为 `6703eba578f19a94acbfc7dd3f0280759348c81a`。WP07 DCO head `6d5a57e0a98b2259407d0aa59c801f11b9972d03` 的 tree 与合并 tree 相同，最终四组为 0/0/0/0、`clean_commit=true`；该提交不是 WP08 的受测提交。

开始、最终门禁前和合并前分别刷新 main、Issue #140 与本轮实际 PR head。保留 DeepSeek/A2–A15、C03/R02、八张已验收工作装静态、ART-W06/W07、并行 A16 #136 / PR #138、iOS #122 / PR #124 与其他主线成果。使用当前账户可写的独立检出，原工作树及已有证据保留。

| 用途 | 文件名 | bytes | SHA-256 |
|---|---|---:|---|
| WP07 最后离手前的书位与左手承重 | `qiguang-work-book-support-release-c03-wp07-release-raw.png` | 1,033,627 | `cd9c62e489f2a6c6699c9b6d93adb60ae068fca2e7f4f701b219904fc74cfe14` |
| W01 衣装、锚点与最终空手目标 | `qiguang-work-outfit-c03-e02-w01-raw.png` | 1,029,511 | `050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb` |
| WP08 已选第三稿 | `qiguang-work-book-hand-release-c03-wp08-release-raw.png` | 1,053,115 | `4e8d3056b13bd78527d3045720f86c334370a17771f57a6315ff61d1a69bbf22` |
| 本轮 ZIP | `qiguang-work-book-hand-release-c03-r01-2026-11-28.zip` | 核对 Issue #140 或公开阶段报告外部登记 | 核对同一外部登记 |

三图均须完整解码为 1086×1448 RGBA8。WP07/W01 原字节复用；三次真实生成的各次输入、完整提示词、原始输出和选择理由按追溯记录复核。前两稿因书过早下降到腿前、左臂撤幅过大未选，第三次仅以 WP07 为输入。W01 是对照原件，不是第三次工具输入。不要沿用 WP07 的“一次生成首稿”描述。

WP08 alpha≥128 包围盒为 `[140,75,947,1328]`，左／右靴底为 1328／1328。相对 WP07 头顶高 1、左靴底低 2、右靴底低 3 源像素；相对 W01 头顶高 4、双靴底低 5。大档参考线可见靴底略低，离线并排未见明显整身跳位；两档可见左拇指／指腹离开金脊、露出的金脊连续，左肘仍弯且袖腕自然，右手接续 WP07。书仍遮中央带扣，底略过短裤翻边，只小幅下移。测量与目视分别记录，不把早期提示中的下移目标作为实测；本机仍需两档实际同台确认，不通过平移归一化掩盖变化。

## 2. 验包、离线查看与测量

1. ZIP 和解包结果放仓库外。先核本次实际大小与 SHA-256，再核 CRC、每件大小／摘要、来源绑定和全部 PNG 完整解码。离线已完整解码的 20 PNG 为三原件、15 板和两张未选输出；本机文件数与 PNG 数以最终清单和实际解码为准，不套用 WP07 的 32/32、18 PNG 或一次生成数字。
2. 按包内 README 的实际参数运行测量、出板和完整验包工具，保存命令与退出码。重建派生板使用独立空目录，保留交付原件、未选输出及已有失败日志。
3. 实际查看 WP07、WP08、W01 三原件及全部 **15 板**：原尺寸三格表 1、两档四底 8、两档浅底参考线 2、眉眼浅深底 2、手袖书浅深底 2。技术解码数与目视数分别登记；未选输出若另行查看，单独记录，不混作正式三原件。
4. 原尺寸三格表应为 3258×1448，按 WP07／WP08／W01 顺序，把每个 1086×1448 格与对应 raw 逐 RGBA 比较，要求实际 3/3 相等。派生板参考线和标签不得写入 raw 或原尺寸三格。
5. 重点看左指、指腹及拇指是否全部离开金脊，右掌和指尖是否延续离书状态，最后接触点是否有可读间隙。书应处于初始下移，仍遮腰带中扣、未跨到腿前低位；左肘仍弯。
6. 复核完整直立闭书的正前路径、宽高、厚度和封边连续性，离手后新露出金脊、手袖与衣装是否连贯。两档均查看间隙及书位，不只依赖放大局部。
7. 另用 W01 核对 E02、头脸、星饰、短袖、马甲、腰线、短裤、腿带与双靴；记录实际头脚差异、书体／手书间隙测量和目视判断。源图不裁紧、重居中、镜像、平移归一化或重编码。
8. WP08 只验离手初段静态；WP08→W01 的切换用于衣装及锚点对照。后续下移、y=1448 越界、收手和正常速度播放均独立记录。

## 3. single 页面原画专项

| 场景 | 计划真实 PNG/UI JSON | 必需比较 |
|---|---:|---|
| WP08 两档四底及浅底参考线 | 10 对 | 双手离书、书位／体积、完整来源、透明边缘、弯肘与头脚 |
| WP07→WP08→WP07，两档浅深底各一轮 | 12 对 | 4 次切入有变化，4 次返回全图逐像素相同 |
| W01→WP08→W01，两档浅深底各一轮 | 12 对 | 4 次切入有变化，4 次返回全图逐像素相同 |

计划共 **34 对**，当前尚未执行。页面设为 186×248 / 372×496 CSS px、DPR 1、100% 缩放；保存整数外包围的原始截图。8 张四底静态关闭参考线，2 张浅底辅助对照开启参考线；往返按各自相同条件比较。UI JSON 由真实页面导出，单图源矩形应为 `[0,0,1086,1448]`，不改写字段迎合姿势标签。

在相同两档浅深底四个条件下，实际点选 WP07→WP08，另选 W01，保存 **4 条观察**及每次可信 click/change 等事件、已解码来源和复用画面索引。分别写清最后接触解除、右手继续离书、初始下移／书体、弯肘、衣装及锚点；默认复用 34 对已有画面。需要补拍时，PNG-only、PNG/UI JSON 配对及复用引用分开计数。失败批次单独归档，不计入正式实收数。

生命周期逐项取证：

- 成功导入与再次导入；来源记录和实际舞台对应。
- 从真实文件选择导入坏 PNG，解码失败后保留已确认 WP08 来源和舞台像素，保存错误前后的来源及像素比较。可信事件与故障模拟分别标注。
- 手动减少动态及适用的系统偏好仿真禁播；真实系统开关未执行时保持未验。页面隐藏仿真同样独立注明。
- **真实重载**回空台，重新导入后**真实关页**；分别记录 pagehide、Blob URL 创建／释放／存活、应用 timeout／interval、待执行 rAF、运行动画与页面／浏览器退出。
- 正式批次记录页面错误、外部请求和捕获失败；清理后存活资源应为 0，创建／释放数量采用本次实际记录，不沿用 WP07 的 62/62 或 1/1。

## 4. 命令与最终 macOS 门禁

本任务在当前 Mac 登录会话执行。云端／Linux 的原画准备、源码检查或局部门禁分别记证，不替代本机原画与 AppKit 结果。临时、检出和证据父目录须由当前账户可写且空间足够，优先沿用实际可用的 SSD 安排。

在仓库根目录，用实际原件及新建／空证据目录执行静态捕获：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$WP08_ARTWORK_PNG" --output-dir "$WP08_STATIC_EVIDENCE" \
  --layout single --with-guides
```

完成专项后如实回写阶段 MD/JSON、brief、五份必要导航和本轮 Issue／实际 PR。形成 DCO 提交后，在最终干净检出运行：

```sh
git diff --check
git diff --check origin/main...HEAD
python3 -B spikes/avatar/public_guard.py
TMPDIR="$WP08_TEMP_PARENT" \
  REDOCLY_TELEMETRY=off REDOCLY_SUPPRESS_NOTIFICATIONS=true \
  python3 scripts/local_checks.py --output-parent "$WP08_CHECK_EVIDENCE"
```

记录实际起止 SHA/tree、工作树状态、平台与工具版本、`contracts / synthetic / art-preview / native-workshop` 四组退出码、`clean_commit`、实际时长和 `summary.json` SHA-256。所有失败及重试回执保留；修复后在最终同一干净提交完整重跑，不拼接局部通过，也不以旧阶段门禁代替本轮。

全部必需项通过后，重新核对远端 PR head 正是最终受测 DCO head，处理最新 main 的并行更新。按既有授权合并后获取**实际 merge SHA 与 tree**，确认合并树与最终受测树逐文件一致，再把 Issue #140 关闭为 Completed。最终门禁后提交内容改变时，重新绑定最终干净提交执行门禁；并行 main 导致合并树变化时，先整合并验证结果。

GitHub Actions 保持关闭。四帧 work-closing、1200 ms 节拍、W06 schema、原生／工作室接口和生产 Binding 各维持原范围。本轮不新增 1800 秒常驻；正常速度放书、后续下沿与收手、真实系统减少动态、物理 2× 与 iPhone 各自专项。

## 5. 完成条件与回报格式

完成条件按实际执行更新：冻结交付包与输入身份核验；三原件及全部 15 板目视、三格逐 RGBA 比对；34 对实采、八次切入／返回和 4 条可信观察；坏图保留、减少动态、真实重载／关页与资源清理；阶段材料和 DCO；最终干净提交完整四组；远端 head、并行 main、实际合并树及 Issue 状态核对。

回报实际受验 SHA/tree、当前 PR head、平台；三原件和 ZIP 实测大小／摘要、CRC／清单／解码；三次生成与未选原因；15 板实际查看数、34 对实收数、八次切入／返回比较与 4 条可信观察；最后离手、初始下移、书体、弯肘、衣装和头脚结论；坏图、减少动态、真实重载及关页的创建／释放／归零结果；页面错误、外部请求、失败批次；最终四组、`clean_commit`、summary 摘要、实际合并树和 Issue 状态。

原图、板图、候选、截图、事件和机器日志留仓库外，仓库只登记脱敏报告和证据索引。未执行项保持待验；本轮静态完成不自动改变后续下沿离场、收手、正常速度播放、生产绑定或平台专项状态。
