# 本地 Codex 阶段任务 · ART-W04 WP06 闭书双手下放初段静态

2026-11-28 · [Issue #134](https://github.com/lgw2023/U-AETHERIA/issues/134) · [制作 brief](../qiguang-work-book-lowering-production-brief.md)。

WP06 本机静态专项已完成。下文保留到包时的任务与复现步骤，最终工程回执见 [PR #135](https://github.com/lgw2023/U-AETHERIA/pull/135)。本任务规定实际新包到场后的验包、静态原画审阅与工程收尾。生成次数、候选、尺寸/摘要及观察以[阶段 MD](../../quality/qiguang-work-book-lowering-c03-r01-2026-11-28.md)、[配对 JSON](../../quality/qiguang-work-book-lowering-c03-r01-2026-11-28.json)和交付清单的实际记录为准；本轮实测结果见阶段报告第 5、6 节。

## 可直接粘贴的简版

```text
继续 U-AETHERIA ART-W04 WP06 闭书双手下放初段静态的本机验包和原画审阅。先读最新 AGENTS.md、CONTRIBUTING.md、WP06 brief、本任务与阶段报告，核对最新 main、Issue #134 和本轮实际 Draft PR。接续基线 main@2eab6cf11e041dae83b4bbdf6dec1219651a011b，tree21aacd33492de97905de8b3aff6f6464efa88cb5；PR #133 已合并、Issue #131 已 Completed，保留后续主线与 A15/iOS 并行更新。

WP03 是闭书握持起点，W01 只作衣装、身份和站位参照。WP06 应保持完整可见的直立闭书、左握脊和右托底，书与双手较 WP03 下移，人物头脚、腰线与短裤保持。三图按 WP03/WP06/W01 交付；分别核对 WP03→WP06 下放、W01 衣装锚点，不将三图算为已完成松手、书本离场或连续放书动画。WP06 已选定第十候选并完成离线审阅；收到新包后执行本机专项，十次生成及九张拒选稿的理由见生成记录。

接收 qiguang-work-book-lowering-c03-r01-2026-11-28.zip，按 Issue #134 或公开阶段报告的实际大小、SHA-256 核验，包内只引用外部登记值。新图 qiguang-work-book-lowering-c03-wp06-lower-raw.png 为1,017,460 bytes、1086×1448 RGBA8，SHA-256为60bcad271a2fda43987d5c692a890102d9f6d96940c432ed0c39298b2c3106fa。先验 CRC、逐件清单、来源及所有 PNG 完整解码。WP03/W01 必须命中本任务原件摘要，保持1086×1448 RGBA8全幅原字节，不裁切、平移对齐、重采样或重编码。原图、板图、截图和机器日志留仓库外。

实际查看三原件及15板，验证原尺寸三格表3/3格逐RGBA相等。single计划34对真实PNG/UI JSON：WP06两档四底及浅底参考线10对；WP03→WP06→WP03和W01→WP06→W01各12对。8次切入应有变化，8次返回须全图零像素差。两档浅深底真实点选WP03→WP06并另选W01，保存4条逐项观察、真实事件和画面索引，默认复用34对画面，额外补拍另计。

完成坏图保留来源及舞台像素、减少动态、真实重载回空台、重新导入后真实关页。回写阶段MD/JSON、brief、导航和本轮Issue/PR，DCO提交后在当前账户可写的独立干净检出完整运行 python3 scripts/local_checks.py，设置 REDOCLY_TELEMETRY=off、REDOCLY_SUPPRESS_NOTIFICATIONS=true，临时目录与证据父目录使用SSD上实际可写且空间足够的位置。记录SHA/tree、平台、四组退出码、clean_commit和summary摘要。核对远端head和最新main后按既有授权合并，再核对实际合并树与受测树一致，最后关闭Issue。GitHub Actions保持关闭；不扩展四帧work-closing、原生或工作室接口，不新增1800秒常驻。
```

## 1. 基线、必读与输入身份

必读 `AGENTS.md`、`CONTRIBUTING.md`、`docs/delivery/ci-cd.md`、`spikes/avatar/art-preview/README.md`、本阶段 brief、[WP03 报告](../../quality/qiguang-work-book-close-c03-r01-2026-11-27.md)、[W01 报告](../../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)及 [#133 最终回执](https://github.com/lgw2023/U-AETHERIA/pull/133)。

接续主线 `2eab6cf11e041dae83b4bbdf6dec1219651a011b`，tree `21aacd33492de97905de8b3aff6f6464efa88cb5`。PR #133 受测 DCO head `a7586faad4880ef97f8971215cd72609aeddff44` 的最终四组均为 0，受测与合并树相同，Issue #131 已 Completed；该事实保留前序状态，不充当 WP06 的受验提交。开始和收尾分别核对最新 main，保留 A15、iOS 及其他并行更新。

| 用途 | 文件名 | bytes | SHA-256 |
|---|---|---:|---|
| WP03 闭书握持起点 | `qiguang-work-book-close-c03-wp03-closed-raw.png` | 1,022,614 | `8fdd0fe2888ed951572f70214b1b83ddbbc43373c12575c4cb4b2d542ce0104c` |
| W01 衣装与锚点 | `qiguang-work-outfit-c03-e02-w01-raw.png` | 1,029,511 | `050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb` |
| WP06 第十候选 | `qiguang-work-book-lowering-c03-wp06-lower-raw.png` | 1,017,460 | `60bcad271a2fda43987d5c692a890102d9f6d96940c432ed0c39298b2c3106fa` |
| 本轮 ZIP | `qiguang-work-book-lowering-c03-r01-2026-11-28.zip` | 见 Issue #134 或公开阶段报告 | 见 Issue #134 或公开阶段报告 |

WP03/W01 为已验收 1086×1448 RGBA8 原件，逐字节复用，不要求重新交付已具备的旧端点。新图保持同画布，实际输入次序、提示词、工具输出、候选与筛选理由按生成记录核对。未有最终选稿或完整交付时，继续明确记录待补，不将旧端点证据记为新图通过。

## 2. 验包与离线复核

1. 在当前账户可写位置建立独立检出，记录本轮实际 SHA/tree 和工作树状态。原工作树及已有失败证据保留。
2. 新 ZIP 放仓库外，先核实际大小和 SHA-256，再核 CRC、逐件大小/摘要、来源绑定与全部 PNG 完整解码。清单件数、PNG 数量按实收记录，不套用 WP05 旧包数量。
3. 按包内 README 的真实参数运行测量、出板/像素核验与完整验包工具，保存命令和退出结果。重建派生板时使用独立空输出目录，不覆盖原件。
4. 实际查看 WP03、WP06、W01 三张原件和全部 15 板。原尺寸三格表应为 3258×1448，按 WP03/WP06/W01 的每个1086×1448格与原件逐RGBA比较，要求3/3格相同。解码成功与目视完成分别记数。
5. 15 板应含原尺寸三格表1张、两档四底8张、两档浅底参考线2张、眉眼浅深底2张、手袖书浅深底2张。三原件保持全幅原字节；局部派生板的源窗按实际记录。
6. 观察 WP03→WP06：书与双手是否向下、闭书是否直立完整、左握脊及右托底是否保持、短袖/裸前臂/腕饰是否连贯。另用 W01 核衣装、腰线、短裤、腿带、头顶与双靴。测量、人工读点与视觉结论分别记录。

## 3. single 页面专项

| 场景 | 计划真实 PNG/UI JSON | 核对重点 |
|---|---:|---|
| WP06 两档四底及浅底参考线 | 10 对 | 下放姿势、透明边缘、全幅来源与头脚 |
| WP03→WP06→WP03，两档浅深底各一轮 | 12 对 | 4 次切入有变化，4 次返回全图逐像素相同 |
| W01→WP06→W01，两档浅深底各一轮 | 12 对 | 4 次切入有变化，4 次返回全图逐像素相同 |

计划合计 **34 对**。使用 186×248 / 372×496 CSS px、DPR 1、100% 缩放，保留整数外包围的原始截图。JSON 从真实页面导出，源矩形核为 `[0,0,1086,1448]`；不可改写导出数据以匹配制作标签。失败捕获批次与正式实收数分别保存。

相同四种舞台条件下，真实点选 WP03→WP06，随后另选 W01 核对身份和锚点，保存4条观察、可信 click/change 等事件、来源与复用画面索引。三图均已由34对场景覆盖，默认复用，不强制再拍12张；额外补证按实际登记。重点观察下放方向与握持，不将 WP06→W01 的硬切计作松手、书本去向或正常速度连续动画。

生命周期另验：成功导入；坏 PNG 解码失败后保留已确认 WP06 来源及舞台像素；减少动态禁播；真实重载回空台；重新导入后真实关页。记录创建/释放/存活 Blob URL、应用超时及间隔定时器、待执行 rAF、运行动画、页面错误、外部请求和页面/浏览器退出。使用系统减少动态模拟或页面隐藏模拟时明确注明，不记为真实系统开关或真实平台事件。

## 4. 命令、工程门禁与收尾

在仓库根目录运行静态捕获；变量指向实际仓库外 PNG 与新建/空证据目录：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$WP06_ARTWORK_PNG" --output-dir "$WP06_STATIC_EVIDENCE" \
  --layout single --with-guides
```

回写阶段 MD/JSON、brief、必要导航与本轮 Issue/实际 PR。形成 DCO 提交后，在最终干净检出执行：

```sh
git diff --check
git diff --check origin/main...HEAD
python3 -B spikes/avatar/public_guard.py
TMPDIR="$WP06_TEMP_PARENT" \
  REDOCLY_TELEMETRY=off REDOCLY_SUPPRESS_NOTIFICATIONS=true \
  python3 scripts/local_checks.py --output-parent "$WP06_CHECK_EVIDENCE"
```

`WP06_TEMP_PARENT` 与 `WP06_CHECK_EVIDENCE` 使用当前账户可写、空间足够的仓库外目录；可沿用前序 SSD 临时目录安排，记录实际路径。完整执行 `contracts / synthetic / art-preview / native-workshop`，记录起止 SHA/tree、平台、工作树状态、`clean_commit`、四组退出码、实际时长及 `summary.json` SHA-256。失败日志保留；修复后的完整复跑单独记证，不拼接不同提交或不同批次的通过结果。

适用原画专项与完整门禁通过后，核对远端 PR head 正是最终受测 DCO head，处理最新 main 的并行更新后按既有授权合并；核对实际合并树与受测树一致后关闭 Issue。若代码或文档在最终门禁后继续变化，应重新绑定最终干净提交运行验收。未通过或未执行的必需项保持待验。

GitHub Actions 保持关闭。WP03/W01、其他工作装静态、#126 时序、#128 原生、#131 工作室、A2–A14、C03/R02 与 DeepSeek 完成结论继续保留。四帧工作装 schema、1200 ms 节拍及原生/工作室接口保持；生产 Binding、真实系统减少动态、物理 2×、iPhone 与完整放书另行专项，本轮不新增1800秒常驻。

## 5. 回报格式

回报实际受验 SHA/tree、平台和 PR head；三原件与 ZIP 的大小/摘要、CRC/清单/完整解码；生成与筛选实情；15 板实际查看数、34 对实收数、8 次切入/返回差异、4 条下放及锚点观察；握持、衣装与头脚结论；生命周期、页面错误、外部请求及失败批次；完整四组退出码、`clean_commit`、summary 摘要、合并树与 Issue 收尾。未执行项保持待验，前序完成证据不计入 WP06 的执行结果。
