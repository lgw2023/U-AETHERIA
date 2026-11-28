# 工作装闭书放下与下沿离场时序 C03 R01：准备记录

日期：2026-11-29 · [Issue #144](https://github.com/lgw2023/U-AETHERIA/issues/144) · [Draft PR #145](https://github.com/lgw2023/U-AETHERIA/pull/145)

**阶段状态：独立播放组已实现，Linux 逻辑与来源检查通过，Chromium 启动前受环境阻断。** 本机 11 原件正常时钟、控制专项和最终 Mac 四组尚未运行；本记录不声明本轮原件时序验收通过。

## 已确认的基线

[WP09–WP14 静态验收](qiguang-work-book-exit-c03-r01-2026-11-28.md)已合并，累计工作装 15 张静态。前阶段 DCO head 为 `67219e02aa83abd09b3f1709966c18ee9e3fba15`，合并提交为 `0ab7823ffe4df9dcd080f09188be053b7170519d`，受测与合并 tree 为 `78356b4e1fc40a80da5af985fd8fcc0a40a53222`。本轮继承原件身份与固定 `1086×1448` 源画布，不将前轮 88 对静态或四组结果计成本轮实测。

11 源身份在历史报告中交叉核对一致；[来源目录](../art-direction/qiguang-work-book-putdown-sources.json)列出原件名、大小、SHA-256 与验收来源。准备工作区实收核验 10 张原件的字节与完整解码，WP03 的当前原件文件缺席，已核对其历史来源身份。本机任务必须从既有已验留档补齐 WP03，再逐件完成全部 11 张实收与实看。本轮新生成 raw PNG 为 0，新大 ZIP 为 0。

## 实现与验证登记

本轮新增独立 `work-putdown` 组及同名一次播放脚本，导出版本为 `pose-0.8`。七个运行时代码/测试/说明文件与本地合成回归快照逐字节相同；该快照为现有样本准备器提供 Git 身份，属于 Linux 针对性回归上下文，不是最终远端受测 head，也不声明完整项目的 `clean_commit=true`。

| 项目 | 本轮实测或状态 |
|---|---|
| 首次 DCO 实现发布 head / tree | `48773af94ed68f96529494bee3587e66f32fc734` / `fb7e1ee458d0529c4557d826055b5a63755d478a`；本次 PR 编号回写只改报告，最终 Mac 受测 head 另记 |
| Linux 合成回归快照 | `2fd5692ac02e9b81d02716e14c1e588a4ae7f800` / tree `a1c932d24df08f0b3ebac23cdad5edf5cc996a94` |
| 环境 | Linux x86_64；Node v24.22.3、Python 3.12.14、Playwright 1.62.1 |
| Node 逻辑 | **56/56**，退出 0；原入口 6、分镜 23、工作室 27，含新增 6 项 |
| Python 与既有公开来源索引 | **8/8**，9 份来源 / **162 字段**，退出 0；索引工具的原件检查为 `not_run` |
| 公开 reference 导出 / `--check` | 均退出 0；仅基础装、工作装两处 `timing_source.sha256` 变化 |
| 独立代码审阅 | 66 项核心 probes 通过；旧 7 组、19 脚本逐字段相等，未发现阻断 |
| Chromium | 64 场景已登记，**实际执行 0、通过 0**；三个入口均在场景开始前因浏览器本体缺失退出 |
| Mac 原件 11/11 实收、正常时钟、控制 | `not_run`；准备工作区实际核验 10 张，WP03 历史身份已核对 |
| Mac 最终完整四组 | 均 `not_run`；本轮未合并 |

第一轮的默认临时目录不可用；第二轮改用可写临时目录后，旧工作室准备器缺 Git 身份。第三轮绑定明确记录的本地 Git 快照，56 项 Node 全过。Chromium 缓存没有可执行体，系统安装也只有启动入口；随后尝试 Playwright 锁定的 headless shell build 1234，官方下载被网关 HTTP 403 拒绝，已停止尝试。三轮原始日志和安装日志均保留。此环境阻断不记成浏览器场景失败或通过，也没有本轮正常时钟、页面零错误或外部请求为零的实测结论。

运行时回执 SHA-256 为 `d4a513dfaba1914267ef960f44145ad852951c7ffad1da3bfe96b0200955f94f`，Node 成功日志 SHA-256 为 `ff8665022f5bf388b48a91606e2cc72047b83419fc6d0560cc1eb84d29385e5e`。七文件身份、实际平台、测试计数、失败历史与日志摘要收录于[结构化记录](qiguang-work-book-putdown-timing-c03-r01-2026-11-29.json)。

既有 `work-closing/work-close` 的 `240/240/180/540 ms` 保持；基础装仍为 43 routes/42 PNG、32 段配置 8360 ms，工作装合书仍为 4 routes/4 PNG、4 段配置 1200 ms。状态机和调度实现未改，严格来源验证未放宽；两处公开参考摘要随共享时序源码更新到 `9d418a03c4d7102d447cb926f2569e23b81abd006e4101c729fc426521ee7e6b`。合成样本准备/校验已由工作室 Node 回归覆盖；已验原件样本的清单重建留给最终源码上的 Mac 任务。

## 候选节拍与控制约定

候选总计 **1860 ms**，未经本机正常时钟验收。11 相位如下：

| phase index | 原件 | 持时 ms | 计划区间 ms |
|---:|---|---:|---:|
| 0 | WP03 | 240 | 0–240 |
| 1 | WP06 | 180 | 240–420 |
| 2 | WP07 | 180 | 420–600 |
| 3 | WP08 | 180 | 600–780 |
| 4 | WP09 | 120 | 780–900 |
| 5 | WP10 | 120 | 900–1020 |
| 6 | WP11 | 120 | 1020–1140 |
| 7 | WP12 | 120 | 1140–1260 |
| 8 | WP13 | 120 | 1260–1380 |
| 9 | WP14 | 120 | 1380–1500 |
| 10 | W01 | 360 | 1500–1860 |

Play 从 WP03 起，1500 ms 进入 W01，耗尽其 360 ms 后完成，完成 index 为 11。普通选组、Stop 和活动脚本减少动态均回 W01；独立静态的减少动态保留所选；自然完成保持 W01，无活动调度。暂停保持游标，恢复走剩余段，隐藏中断后不自动续播。

导入开始先同步时钟并取消；成功导入原子替换来源，仍绘制被取消时的姿势，不隐式复位为 W01。失败保留旧确认来源/像素，迟到导入不得覆盖后发状态。WP03 与旧合书端点逐字节共用，但本轮不验跨组选组无缝串接。

## 本机证据计划与实际

| 项目 | 计划 | 实际状态/数量 |
|---|---:|---|
| 原件实收及实看 | 11 张 | `not_run` |
| 两档浅深底静态 PNG/UI JSON | 44 对 | `not_run` |
| 正常时钟完整轮 | 8 轮 | `not_run`；实际耗时未填 |
| 自然完成 UI JSON | 8 份 | `not_run`；不计作 PNG/JSON 对 |
| 接缝观察 | 40 项 | `not_run`；引用八轮，不计作新轮/新对 |
| 控制 | 39 项 | `not_run` |
| 缺件 | 3 项 | `not_run` |
| 导入与竞态 | 5 项 | `not_run` |
| 生命周期 | 3 项 | `not_run` |
| Stop 全图零差 | 13 次、另实采 13 对 PNG/UI JSON | `not_run`；与 44 对静态分列 |
| 其他新增截图/JSON、复用、失败尝试 | 按实际 | 尚未产生本机数据 |

39 项控制为 11 相位 Stop、11 相位改选、3 暂停恢复、暂停后 Stop 1、静态 Stop 1、跨组 2、两类减少动态三状态 6、独立静态减少动态 2、隐藏 2。与缺件/导入/生命周期合计 **50 个计划案例**。W01 基线取自四条件静态，Stop 引用基线不重复计实采。

正常实播应保留连续画面、实际赋图/相位事件、自然完成 JSON，区分计划时间轴和实际观测耗时。11 相位必须实际呈现、末段完整耗尽，禁止以离线板或合成时钟替代。十接缝 × 四条件的观察重点和有限控制矩阵详见[完整本机任务](../art-direction/prompts/qiguang-work-book-putdown-timing-local-codex-2026-11-29.md)。本初稿没有新增原画视觉通过结论。

## 本机最终工程门禁

| 门禁/回执 | 本轮实际 |
|---|---|
| 平台、Python / 浏览器、起止时间、实际耗时 | `not_run` |
| 起止受测 DCO SHA / PR head | `null` |
| 起止受测 tree | `null` |
| contracts / synthetic / art-preview / native-workshop | `null / null / null / null`，均未运行 |
| clean_commit | `null` |
| summary SHA-256 / 仓库外证据索引 | `null` |
| 实际合并提交 / tree / 文件差异 | `null` |

最终须在独立干净检出同一 DCO head 跑完整 `python3 scripts/local_checks.py`，四组全 0 后核对 PR head 与实际合并树，确认与受测树逐文件零差再关闭 Issue。共享时序源码摘要变化时，用旧原 PNG 和当前准备器重建既有基础装/工作装样本清单；不手改旧摘要绕过校验。

GitHub Actions 保持关闭，本轮新增 1800 秒常驻为 0。新原生放书路线、物理 2×、iPhone、真实 macOS 系统减少动态开关和生产衣装 Binding 继续各自专项。机器证据留在 SSD 仓库外，公开记录只回写事实、索引和必要摘要。

[brief](../art-direction/qiguang-work-book-putdown-timing-brief.md) · [来源目录](../art-direction/qiguang-work-book-putdown-sources.json) · [本机任务](../art-direction/prompts/qiguang-work-book-putdown-timing-local-codex-2026-11-29.md) · [结构化记录](qiguang-work-book-putdown-timing-c03-r01-2026-11-29.json)
