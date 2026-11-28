# 本地 Codex 阶段任务 · ART-W04 WP05 转书与下移握脊

2026-11-28 · [Issue #123](https://github.com/lgw2023/U-AETHERIA/issues/123) · [制作 brief](../qiguang-work-book-turn-production-brief.md)。

当前 WP05 第二稿已产出，15 板离线审阅已完成，本机专项待验。本任务规定新包到场后的本机验收；实际交付与阶段状态以[阶段 MD](../../quality/qiguang-work-book-turn-c03-r01-2026-11-28.md)及[配对 JSON](../../quality/qiguang-work-book-turn-c03-r01-2026-11-28.json)为准。

## 可直接粘贴的简版

```text
继续 U-AETHERIA ART-W04 WP05 转书与下移握脊的本机验包和静态原画审阅。先读最新 AGENTS.md、CONTRIBUTING.md、WP05 brief、本任务和阶段报告，核对 main 与 Issue #123 中的本阶段 Draft PR；本轮接续 main@3286fd314580b5410ac5a14440750e2a074d8c52，已含 WP04 与 A13，保留后续并行更新。

WP04 已随 PR #119 合并，Issue #118 Completed；其34对真实网页证据、8次返回零差、4条顺序观察、生命周期与最终四组全部通过，作为已完成前序保留。WP05 从 WP04 编辑起点向 WP03 终点补金脊左转、左指下移握脊、右掌随底角承托的一步。WP05实际生成两次、返回两稿，首稿过近WP03未选，第二稿作为桥接候选已完成离线审阅，继续本机验收；收到实际新包后执行下列任务，不要求再次回传已有端点。

接收 qiguang-work-book-turn-c03-r01-2026-11-28.zip，按 Issue #123 或公开阶段报告登记的 ZIP 大小及 SHA-256 核验；包内任务只引用外部登记值，避免本包自引用摘要。WP05 为 qiguang-work-book-turn-c03-wp05-turn-raw.png（1,043,365 bytes，SHA-256 e4e50c18ce0dde100ad75c4c2cbefa19053de9fba4a2881536ff4574cb73f6be）。先验CRC、逐件清单、来源与PNG完整解码，WP04/WP03必须命中本任务旧原件摘要；原图、截图和机器证据留仓库外。

实际查看WP04/WP05/WP03三原件和15板；核对三格逐RGBA相等、金脊逐步向画面左侧转、左指沿缘下移、右掌托底、短袖/裸臂/腕饰与头脚。single页面计划34对真实PNG/UI JSON：WP05两档四底及浅底参考线10对；WP04→WP05→WP04和WP03→WP05→WP03各12对。8次切入应有变化，8次返回须逐像素恢复；两档浅深底实际点选WP04→WP05→WP03，另存4条顺序观察和真实事件，默认复用34对画面。这不等同完整四姿势动画。

完成导入、坏图保留来源及舞台像素、减少动态、真实重载回空台、关页清理。回写阶段MD/JSON、brief、必要导航与本轮Issue/PR，DCO提交后在当前账户可写的独立干净检出运行完整 python3 scripts/local_checks.py（REDOCLY_TELEMETRY=off、REDOCLY_SUPPRESS_NOTIFICATIONS=true），记录实际SHA/tree、平台、四组退出码、clean_commit和summary摘要。核对远端head、主线更新及合并树后按既有授权收尾；GitHub Actions保持关闭，本切片不新增1800秒常驻。
```

## 1. 基线与输入

必读 `AGENTS.md`、`CONTRIBUTING.md`、`docs/delivery/ci-cd.md`、`spikes/avatar/art-preview/README.md`、本阶段 brief、[WP04 本机报告](../../quality/qiguang-work-book-closing-c03-r01-2026-11-28.md)、[WP03 报告](../../quality/qiguang-work-book-close-c03-r01-2026-11-27.md)及 [#119 最终回执](https://github.com/lgw2023/U-AETHERIA/pull/119)。

接续主线为 `3286fd314580b5410ac5a14440750e2a074d8c52`，tree `8233ae0a6c8413884e2d9116008ce2c8872e6eed`。WP04 受测 DCO head `989a249e0a4a66e3ee593bc26a7ec05f862278a8` 的最终四组均为 0，合并树与受测树一致；该结果只用于保留前序完成状态，不充当 WP05 受验提交。

| 角色 | 文件名 | bytes | SHA-256 |
|---|---|---:|---|
| WP04 起点 | `qiguang-work-book-closing-c03-wp04-mid-raw.png` | 1,043,555 | `bd1380cf6267ad184ba9e83f1d43de60d0f7ccd50d05d84eb6b862b44389d61b` |
| WP03 终点 | `qiguang-work-book-close-c03-wp03-closed-raw.png` | 1,022,614 | `8fdd0fe2888ed951572f70214b1b83ddbbc43373c12575c4cb4b2d542ce0104c` |
| WP05 新候选 | `qiguang-work-book-turn-c03-wp05-turn-raw.png` | 1,043,365 | `e4e50c18ce0dde100ad75c4c2cbefa19053de9fba4a2881536ff4574cb73f6be` |
| 本轮 ZIP | `qiguang-work-book-turn-c03-r01-2026-11-28.zip` | 见 Issue #123 或公开阶段报告 | 见 Issue #123 或公开阶段报告 |

两端点为已验收 1086×1448、RGBA8 原件。新图实际尺寸、alpha、bytes/SHA 按交付记录核对；全部原件保留全幅与原字节。WP04 是编辑目标、WP03 是结构参考，实际输入及生成信息以新包为准。旧原件已具备；本轮实际生成两次、返回两稿，首稿因过近终点未选，第二稿已完成 15 板离线审阅，继续本机验收。新包与实际审阅状态按阶段记录更新。

## 2. 接收新包与离线复核

1. 核对最新 main 与本轮 Issue/PR，记录实际 SHA。使用当前账户可写的独立检出，保留原工作树及所有后续主线成果。
2. 将新 ZIP 保存仓库外，先核大小和摘要，再核 CRC、逐件清单、来源绑定及 PNG 完整解码。新包件数按实际清单记录。
3. 按新包 README 的真实参数运行测量、出板/图像核验与完整验包工具，保存命令和退出结果。WP04/WP03 必须命中上表摘要；若重建板图，使用独立空输出目录。
4. 实际查看三张原件和全部 15 板，核对三格表逐 RGBA 相等，记录每张查看结果。头脚算法测量与手书人工读点分别记录；人工读点不得伪装成精确像素阈值。
5. 围绕 WP04→WP05→WP03，逐项观察金脊、左指、右掌、页口、短袖/前臂/腕饰和头脚。候选、实际离线审阅及网页结果分别登记。

## 3. single 页面原画专项

| 场景 | 计划真实 PNG/UI JSON | 核对重点 |
|---|---:|---|
| WP05 两档四底及浅底参考线 | 10 对 | 新姿势、透明边缘、全幅来源与头脚参考线 |
| WP04→WP05→WP04，两档浅深底各一轮 | 12 对 | 4 次切入变化、4 次返回全图逐像素相同 |
| WP03→WP05→WP03，两档浅深底各一轮 | 12 对 | 4 次切入变化、4 次返回全图逐像素相同 |

计划总数 34 对。相同四种条件下另实际顺序点选 WP04→WP05→WP03，保存 4 条观察和真实 click/change 等页面事件、已解码来源与复用画面索引。按计划上述 34 对覆盖三姿势，默认复用，不强制重复捕获 12 张；额外补证按实际数量登记。

用 186×248 / 372×496 CSS px、DPR 1、100% 缩放。保留整数外包围原始截图，JSON 从真实页面导出，核对源矩形 `[0,0,1086,1448]`；不能改写导出数据匹配制作标签。失败批次与正式收集数分开。

逐项记录金脊是否由 WP04 中轴附近向 WP03 左侧移动，左指是否沿缘下移且有遮挡/接触，右掌是否连续承托并随底角调整。相同画布下核对 E02、衣装侧别、头顶与双靴，记录真实可见接缝。此项属于三姿势静态观察，不登记为 WP01→WP04→WP05→WP03 完整动画或正常速度实播。

生命周期另验：成功导入；坏图解码失败后保留已确认 WP05 来源及舞台像素；减少动态禁播；真实重载回空台；重新导入后真实关页。记录创建/释放/存活 URL、应用超时与间隔定时器、待执行动画帧、运行动画、页面错误、外部请求以及页面/浏览器退出。

## 4. 命令与收尾

仓库根目录静态捕获；变量指向实际仓库外 PNG 与新建/空证据目录：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$WP05_ARTWORK_PNG" --output-dir "$WP05_STATIC_EVIDENCE" \
  --layout single --with-guides
```

回写阶段 MD/JSON、brief、必要导航和本轮 Issue/PR，DCO 提交后在最终干净 head 执行：

```sh
git diff --check
git diff --check origin/main...HEAD
python3 -B spikes/avatar/public_guard.py
REDOCLY_TELEMETRY=off REDOCLY_SUPPRESS_NOTIFICATIONS=true \
  python3 scripts/local_checks.py --output-parent "$WP05_CHECK_EVIDENCE"
```

完整执行 contracts、synthetic、art-preview、native-workshop，记录起止 SHA、tree、平台、工作树状态、`clean_commit`、各组退出码与 summary 摘要。适用原画专项及必需门禁通过后，核对最新 PR head、主线更新和合并树，再按既有授权合并与关闭 Issue。

GitHub Actions 保持关闭。WP03/WP04、A13、C03/R02、ART-W06/W07 与 DeepSeek 已完成结论继续保留。工作装生产绑定、原生接入、物理 2×、iPhone 与完整连续动作按各自范围推进，本阶段不新增 1800 秒常驻。

## 5. 回报格式

回报实际受验 SHA/tree、平台和 PR head；三原图与 ZIP 大小/摘要、CRC/清单/解码；15 板实看数、34 对实收数、8 次切入/返回差异、4 条顺序观察；手书与头脚结论；生命周期、错误与失败批次；完整四组退出码、summary 摘要、合并树与 Issue 收尾。未执行项保持待验，旧端点证据不算作本轮新图执行结果。
