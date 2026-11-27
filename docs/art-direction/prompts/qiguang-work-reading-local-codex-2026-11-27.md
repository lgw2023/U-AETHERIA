# ART-W04 · 工作装阅读 WP02 本地 Codex 任务

**日期：** 2026-11-27 · **Issue：** [#111](https://github.com/lgw2023/U-AETHERIA/issues/111)。

本页保留制作环境中断时的接手任务。已完成的本机验收见[阶段报告](../../quality/qiguang-work-reading-c03-r01-2026-11-27.md)。

## 可直接粘贴的简版

```text
请接手 U-AETHERIA Issue #111 的 WP02 阅读姿势交付。先读最新 AGENTS.md、CONTRIBUTING.md、本阶段制作 brief 与阶段 MD/JSON；启动基线 main 为 030e643736f226f8c467bf9a5e996bb3e39597ed，保留 WP01 #110/#109 和后续成果。

WP02 第一稿已在 ChatGPT 对话返回，但制作执行环境断开，15张离线板和ZIP尚未生成。先取得用户下载的候选PNG：建议名 qiguang-work-reading-c03-wp02-read-raw.png，预期1046096 bytes，SHA-256 640b1bf72ad4c09026760baf54eb6a9ce828fc0fbe52b35fd7f848c4dfcab5b7；核验后完整解码为1086×1448、8-bit RGBA，再按原字节放到仓库外新目录。下载字节不符时如实记录，不把重编码副本登记为原输出。

复用已验收WP01包里的W01/WP01和离线工具，按完整任务适配W01/WP01/WP02三图与15张板，实看眉眼、页角、托手、书脊、两档深浅底和脚底，完成清单/ZIP/验包。原画有阻断项时记录返修，不以工具成功代替目视。

既有single网页入口：WP02静态10对，WP01→WP02→WP01四轮12对，W01→WP02→W01四轮12对，计划34对真实PNG/UI JSON及8次旧端点恢复像素比较；验证导入、失败保留、减少动态、真实重载、退出清理。回写实际结果、DCO提交，再跑最终干净head四组；通过且head一致后按既有授权合并关闭#111。Actions保持关闭，P04已验收比较不重跑。本轮不安排新1800秒常驻。
```

## 1. 目标、基线与必读

制作WP02静态阅读关键姿势，以WP01作为唯一编辑输入，W01仅作对照。小档要分清正视等待与落页阅读，手指与页片接触成立，右托手／书脊／脚底可比较。主线基线 `030e643736f226f8c467bf9a5e996bb3e39597ed`，WP01已在#110合并、#109 Completed。

阅读：`AGENTS.md`、`CONTRIBUTING.md`、[本地门禁](../../delivery/ci-cd.md)、[制作brief](../qiguang-work-reading-production-brief.md)、[本阶段记录](../../quality/qiguang-work-reading-c03-r01-2026-11-27.md)、[WP01已验收报告](../../quality/qiguang-work-book-c03-r01-2026-11-27.md)、[Q版规范](../chibi-design.md)及[美术质量标准](../asset-quality-standard.md)。读取最新主线并保留随后合入的成果。

## 2. 取得原图与完整解码

当前制作会话的文件执行环境不可用，不能假定已有可下载ZIP。从对话中的生成图下载原始PNG，显式设置 `ART_W04_WP02_SOURCE` 为实际路径。核对：

- WP02：1,046,096 bytes，SHA-256 `640b1bf72ad4c09026760baf54eb6a9ce828fc0fbe52b35fd7f848c4dfcab5b7`。
- WP01：1,049,694 bytes，SHA-256 `0a3fd9c2e9f535fac397845efc3467afed63165fad4f68466703f3021039d3c7`。
- W01：1,029,511 bytes，SHA-256 `050ca2de311b162f6029420a0c8f4f149c8fede24d80eb6e95cd015a2e8905eb`。

后两件使用既有WP01验收包的原字节副本，不通过截图或板图裁出。三图在仓库外当前账户可写的新交付目录分别放入 `raw/`，WP02用建议文件名 `qiguang-work-reading-c03-wp02-read-raw.png`。检查PNG头8-bit RGBA、Pillow完整 `load()`、画布1086×1448、alpha极值和透明边缘，核验前后字节不变。下载或来源不符时保留实测，不为凑摘要改原件。

## 3. 完成离线产物、工具与包

制作会话曾准备适配脚本但未执行；若本机未取得它们，复用已验收WP01包的 `tools/build-offline-proof.cjs`、`measure-inputs.py`、`verify-package.py`，放入新的交付目录并做以下明确修改：

1. 三源顺序改为W01／WP01／WP02，全部指向 `raw/`。写入本节真实摘要，去除P04副本比较逻辑；不要更改旧包。
2. 无标签表3258×1448，以直接RGBA行复制保证三格与原件相同，实际重读逐格核验。
3. 两档186×248／372×496，浅／深／灰／棋盘8板，加浅底参考线2板。
4. 眉眼窗 `[300,460,805,800]`（505×340），手袖书窗 `[250,780,850,1160]`（600×380），各浅／深2板。源像素取窗只用于对照，原图不裁紧。连同无标签表共15张PNG。
5. 测量alpha≥1、≥16、≥128外包围、双靴局部；WP01→WP02可记录眉眼／手页／全图的RGBA变化，不设“应为零”的生成门槛。
6. 实际看三源和全部15板，记录视线可读性、指页接触、书体与脚底变化。保存完整提示词（见配对JSON）、输入和生成记录、离线MD/JSON、工具与本地任务，生成FILE-MANIFEST和ZIP。
7. 运行完整验包器、核ZIP CRC、每件bytes/SHA和3/3表格像素；回报真实脚本参数与执行结果。任何适配尚未运行都标待验。

本轮不重跑P04源比较。15板和ZIP成功后才把阶段状态更新为“候选完整交付”。

## 4. 实际网页专项

沿用 `spikes/avatar/art-preview/index.html` 的single模式。先捕获新候选（证据目录必须已创建且位于仓库外）：

```sh
node spikes/avatar/art-preview/capture-review.cjs \
  --image "$ART_W04_WP02_SOURCE" \
  --output-dir "$ART_W04_READING_EVIDENCE/wp02-static" \
  --layout single --with-guides
```

计划证据：

| 内容 | 对数 |
|---|---:|
| WP02两档四底及参考线 | 10 |
| 两档×浅深合计4轮WP01→WP02→WP01 | 12 |
| 两档×浅深合计4轮W01→WP02→W01 | 12 |
| 总计 | 34 |

8次返回画面与同页同档旧端点逐像素比较。每档每底分轮取证，保留失败批次但单列；实际PNG和真实页面下载JSON配对，记录DPR、缩放、整数外包围及全幅source frame。single中的expression等null字段按真实导出保留，不替换成新的表情ID。

逐项实看：WP01正视和WP02落页能否区分，双眼是否仍睁开、是否误读为委屈或困倦；左页角与指尖相接、页块及金脊连续，右托手与袖臂分界可读；头脚、书宽和站位差异具体记录。静态往返不记成连续翻页或完整动作验收。

验证导入、坏图保留、减少动态、真实重载回空台、关页后对象URL及调度清理；记录页面错误和外部请求。私有原图／UI JSON／截图／机器路径放仓库外。

## 5. 回写、最终门禁与回报

回写本阶段MD/JSON、brief、导航、Issue/PR，保留#109/#110已完成证据。修复阻断项后DCO提交，在最终干净head执行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
python3 scripts/local_checks.py --output-parent "$ART_W04_READING_EVIDENCE/checks"
```

记录实际平台、运行前后SHA、四组退出码、clean_commit、summary摘要。适用原画专项与四组通过、PR head等于受测SHA后按授权合并，核对合并树并关闭#111。回报启动／取证／受测／合并SHA、候选与包摘要、15板和真实网页各自数量、目光／提页／站位观察、8次旧端点恢复、生命周期及下一交付。
