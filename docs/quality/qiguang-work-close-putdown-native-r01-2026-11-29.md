# 工作装合书至空手原生样本 R01 本机验收

独立样本沿用网页 2820 ms。当前账户的 AppKit 可见窗口为 610×362 pt，PortraitView 为 186×248 pt，屏幕 backing scale 为 1。真实系统减少动态关闭，有效值关闭，输入来源为 system。合成偏好夹具由工程门禁单独执行。[规格](../art-direction/qiguang-work-close-putdown-native-brief.md) · [本机任务](../art-direction/prompts/qiguang-work-close-putdown-native-local-codex-2026-11-29.md)

## 原件与实窗

候选提交 `344d440f56696cb9fe18829aa96b1cbcd78bcaec` 实收十四条 route 和十四份不同的 1086×1448 RGBA8 PNG。已核对 #146 intake、两份已验索引、完整解码及复制后字节。WP03 共享一份，新增原画 0。十四次静态 snapshot 共 56 PNG、14 JSON。四张条件总览逐姿势查看，浅深底均能辨认书脊、撤托手和离手位置，头顶至鞋底的定位稳定。2× 为离屏渲染。

两次原件基线从首张赋图至完成分别为 **2827.874、2826.746 ms**。WP03 实驻 540.563、541.087 ms，一次合书后直接转 WP06。末段 W01 实驻 360.084、360.316 ms，完成后调度归零。另录自有原生窗口两轮，耗时 2831.676、2826.634 ms。录像逐帧匹配十四张静态基准，并查看两轮全部相位画面。闭书在腰前稳住后随双手下降，撤托和离手可辨；书经过靴前，WP14 仅剩下沿细条，切至 W01 空手时位置连续。观测由代理查看实采画面，单独人工签收 0。

## 控制与故障

四处 Stop 在 WP04、WP03、WP11 和末段 W01 触发，额外取得 16 PNG、4 JSON，十六张与同条件 W01 全幅 RGBA 零差。四次 Stop、两处手选、减少动态、隐藏和成功 reload 共九次取消均观察至旧截止之后，迟到事件 0。减少动态下可手选，显式 Play 回 W01，解除后保持。

静态错误来源保留原图和代次。播放中缺 WP01 的 reload 与活动 snapshot 均被拒绝，该故障轮继续至完成，实测 2826.092 ms，单独计数。普通及减少动态下成功 reload 均更新代次并显示 W01。quit、EOF 和程序触发 NSWindow 关窗各退出 0，退出回执计时器、图源、缓存及存活自有进程为 0。原生 Pause/Resume 返回不支持。新增长驻观测 0 次。

共享准备逻辑首次回归有 1/33 失败，旧四源校验的报错文字发生变化。恢复旧契约后同组 33/33 通过。证据根为 SSD 仓库外的 `issue148-native-r01`，其中 `candidate01` 保留原始画面与逐段赋图，`portable.log` 和 `portable-fixed.log` 保留修复前后记录。最终受测提交重新制包、构建后的精确耗时、匹配回执、四组及合并核树结果持续记录在 [PR #149](https://github.com/lgw2023/U-AETHERIA/pull/149)。[候选数据与摘要](qiguang-work-close-putdown-native-r01-2026-11-29.json)
