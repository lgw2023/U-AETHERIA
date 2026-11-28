# 栖光工作装合书原生样本 C03 R01：开发与待验记录

**日期：2026-11-28 · 状态：Draft。独立原生样本、准备器、驱动及便携检查已交付；本阶段 AppKit 原件专项和最终 macOS 四组待执行。**

关联 [Issue #128](https://github.com/lgw2023/U-AETHERIA/issues/128)。操作入口为[原生 brief](../art-direction/qiguang-work-closing-native-production-brief.md)和[本机任务（含可复制短版）](../art-direction/prompts/qiguang-work-closing-native-local-codex-2026-11-28.md)，结构化记录见[同名 JSON](qiguang-work-closing-native-c03-r01-2026-11-28.json)。

## 1. 已接受的前序

[PR #127](https://github.com/lgw2023/U-AETHERIA/pull/127) 已合并为 `c09babbcf15b53dd8e4c86fb9d08572942846d29`，[Issue #126](https://github.com/lgw2023/U-AETHERIA/issues/126#issuecomment-7233782981) 已 Completed。最终受测 head 为 `8b48b842cfe940814451d90b2bf9d7fda8d8390d`，受测与合并 tree 同为 `df816087e674c41940f606c6458e47d9f7dc696b`。

网页 R01 的 16 对静态、8 轮正常时钟播放和 8 份完成 JSON、12 项接缝、22 个控制场景及六次 Stop 零差已接受；完整四组 `0/0/0/0`、`clean_commit=true`。旧失败记录保留。固定网页原画源码至最终 DCO 提交仅变动 8 份文档，其余 735 个叶对象一致。细项归[前序报告](qiguang-work-book-closing-timing-c03-r01-2026-11-28.md)，不计入本轮原生实播次数。

## 2. 本次实现

新增独立 `qiguang-work-closing-sample/v1` 样本与 `qiguang-work-sample` AppKit 入口。四条 route 为 `work/WP01`、`work/WP04`、`work/WP05`、`work/WP03`；正常进入与 Stop 为 WP01，自然完成与活动减少动态为 WP03。减少动态开启时新加载静态 WP03，手选静态原件可用；隐藏取消并保留当时原件，恢复不续播。失败换包保留确认包和代次，活动分镜继续；成功换包取消旧播放并按当前设置静态进入。

时序从共享网页 core 导出，保留 **240/240/180/540 ms，总计 1200 ms**。共用 `WorkshopPlayer` 仍负责播放计时，共用 `PortraitView` 仍负责渲染。自然完成的内部 `portrait` 别名明确映射到 WP03，trace 保留播放器实际事件。独立入口不提供暂停/恢复。

新增自动驱动已接入 `native-workshop`。其计划包括四姿势静态 **16 PNG / 4 份配对 JSON**、两轮完整正常播放、四相位 Stop/改选/减少动态/隐藏，以及静态 Stop、播放中截图拒绝、坏包不中断、普通/减少动态换包和 quit/EOF/程序关窗清理。故障场景的完整播放与两轮正常播放分开记数。每份静态 JSON 绑定四张密度/背景图，离屏 2× 不计为物理屏幕 2×。

正式驱动要求样本 `source_commit`、二进制 `build_source_commit` 与当前干净 HEAD 相同，拒绝 dirty 构建；`--binary` 同样检查。构建前后核对源码及编译输入摘要，驱动固定已校验 manifest 的字节摘要并逐进程核对。各段工程持时容差为 −15/+100 ms，累计边界及总时长为 −30/+150 ms；实际事件时间照录，视觉节拍另审。

## 3. 本轮实际执行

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

## 4. 本机收尾条件

在当前 PR 的独立干净检出重新准备样本、编译并执行原件专项。实看本轮 16 张原生 PNG，观察至少两轮完整原件正常时钟播放，记录真实赋图时序、各段持时、窗口/视图尺寸和 backing scale。按 driver 分别核对控制、坏包、换代及三种退出路径；实际系统输入、合成夹具、程序窗口操作与人工目视分别记证。

随后在最终干净 DCO head 完整执行 `python3 scripts/local_checks.py`，记录 contracts / synthetic / art-preview / native-workshop 的实际退出码、SHA/tree、平台、`clean_commit` 与回执摘要。所有适用项通过后按已有授权核对 PR head、合并树并关闭 #128；当前保持 Draft。

本轮未运行物理 2×、iPhone 或新的 1800 秒常驻。生产衣装 Binding、A14、iOS 及既有 W06/W07 沿各自入口推进；共享播放器、视图与网页时序源码保持既有版本。GitHub Actions 保持关闭。
