# WP02 工作装阅读原画本机验收

接受 WP02 第一稿作为工作装静态阅读姿势。一次生成返回一件候选。制作环境中断后，本机从下载原件恢复交付，完成 15 张离线板和 single 页面 34 对 PNG／UI JSON。原画取证提交为 `ff82881aecd1df62bce04b7243543bac4ac8b2ce`。最终干净提交的四组回执和合并树核对见 [PR #112](https://github.com/lgw2023/U-AETHERIA/pull/112)。

## 1. 前序基线已完成

远端main核对为 `030e643736f226f8c467bf9a5e996bb3e39597ed`，与#110受测head `5407459f0842ea218594c5e385de0695e4e94d74` 的tree均为 `67bbe81ba6eda15fe1535632ce9c445780f6a858`。#109已Completed。

[WP01已验收报告](qiguang-work-book-c03-r01-2026-11-27.md)登记30对计划内网页证据、4对历史P04补拍、四轮返回W01零像素差。P04两份源图有25,253个RGB差异像素、Alpha相同；四组目标尺寸截图一致。上述是前序结论，本轮不重计或重跑。

## 2. 原件与离线包

WP01 是唯一绘制输入，W01 用于空手对照。两件取自 #110 已验收 ZIP。WP02 下载件为 `qiguang-work-reading-c03-wp02-read-raw.png`，1,046,096 bytes，SHA-256 `640b1bf72ad4c09026760baf54eb6a9ce828fc0fbe52b35fd7f848c4dfcab5b7`。三件均按预期字节及摘要核对并用 Pillow 完整解码，1086×1448、8-bit RGBA，alpha 极值 0–255。WP02 四边 alpha 均为零。三图表按 W01、WP01、WP02 排列，重读后 3/3 格 RGBA 与完整原件相同。

交付 ZIP `qiguang-work-reading-c03-r01-2026-11-27.zip` 为 14,506,296 bytes，SHA-256 `0d1fca778a01aa1c94a36dbaca7ae8fe2c3febc410d6cafa1d9ad2ab56e8724c`。ZIP CRC 通过，31 件含清单。解压后 30/30 件大小及 SHA-256 通过，完整验包器退出 0。随包保存三原图、完整提示词、来源、测量、目视记录与工具。

在包根运行 `python3 tools/measure-inputs.py .`，`node tools/build-offline-proof.cjs .`，再运行 `python3 tools/verify-package.py . --art-only`。完整验包命令为 `python3 unpacked/tools/verify-package.py unpacked`。15 板包括同尺度三图表 1 张、两档四底 8 张、浅底参考线 2 张及眉眼、手袖书各 2 张。两处源窗分别为 [300,460,805,800]、[250,780,850,1160]。

## 3. 目视与站位

186×248 CSS px 下，WP01 正视的虹膜接近圆形，WP02 上眼睑降低，目光落向书页，双眼依然能看见金色虹膜和高光。眉线平缓、嘴角平直，两档均读作安静阅读。小档可以分清左右手分工。372×496 下可看清画面左指尖接着一处弯起的页角，页片回到页块和装订处，右掌包住封面下沿，裸前臂、腕带和短袖分界清楚。

金脊贯通上下。源图 y=975 的两侧封面金边外端从 x=416…666 变为 415…667，两端间距增 2 像素。y=990 的中脊金色段均为 x=534…560。alpha≥128 半开框从 WP01 [142,78,945,1324] 变为 WP02 [141,77,946,1326]。头顶高 1、左右靴底均低 2 源像素，靴底对应两档约 0.34／0.69 CSS px。四底对照可跟踪轮廓，深底的靴缘对比较低。往返观察未见明显跳位。

## 4. 本机 single 页面

macOS 26.5.1（25F80，arm64），Playwright 1.62.1，Chromium 151.0.7922.34。DPR 1、缩放 1。原入口单图导入，PNG 截自舞台，配对 JSON 由页面导出。全幅 source frame [0,0,1086,1448]，expression、expressionOrder 及 outfit 均为 null。两档舞台取整截图为 187×249／373×497 px。

| 场景 | 实收 PNG／UI JSON | 返回旧端点 |
|---|---:|---|
| WP02 两档四底及浅底参考线 | 10 对 | 静态 |
| WP01 → WP02 → WP01，两档浅／深底 | 12 对 | 4/4 次零差 |
| W01 → WP02 → W01，两档浅／深底 | 12 对 | 4/4 次零差 |

逐轮核对中间截图确有变化，返回截图的所有 RGBA 像素恢复。坏 PNG 触发解码错误，WP02 图源与舞台像素保留。减少动态开关生效，启用时播放禁用。实际 reload 后回到空台，随后重新导入并关闭页面。重载释放 2/2、关页释放 1/1 个对象 URL。两次 pagehide 观测中应用定时器、动画帧与运行动画均为零。三个浏览器批次均为零页面错误、零外部请求。

仓库外证据索引为 `art-w04-wp02-pr112-local`。静态、往返与生命周期分别见 `wp02-static/manifest.json`、`rounds-final/manifest.json`、`lifecycle/manifest.json`；八次像素比较见 `pixel-comparison.json`。各回执摘要、逐轮数值与完整生成提示词见[配对 JSON](qiguang-work-reading-c03-r01-2026-11-27.json)。

本次验收覆盖静态原画及网页。工作装原生接入、物理 2×、iPhone、连续翻页和新的 1800 秒常驻均未验证。后续制作取放书过渡。
