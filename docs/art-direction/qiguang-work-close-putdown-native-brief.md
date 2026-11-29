# 工作装合书至空手原生样本 R01

[#148](https://github.com/lgw2023/U-AETHERIA/issues/148) 接续[网页十四相位](qiguang-work-close-putdown-brief.md)及[四源原生样本](qiguang-work-closing-native-production-brief.md)。独立私有 schema 为 `qiguang-work-close-putdown-sample/v1`。准备器从两份已验索引取得十四个 basename 和身份，从共享网页源码导出 `getScript('work-close-putdown')`。按原画布及 alpha 逐字节复制至仓库外。

AppKit 窗口用 WorkshopPlayer 在 PortraitView 实际赋图。正常入口、Stop、成功 reload、减少动态回退和自然完成均显示 W01。显式 Play 从 WP01 开始，660 ms 进入 WP03、1200 ms 下放、2460 ms 进入 W01，2820 ms 耗尽末段。播放器内部 portrait 使用 W01 的原件。静态改选和隐藏均取消旧轮，隐藏恢复后保持。候选包完整核验和解码成功才替换，失败时保留原播放及代次。Pause 和 Resume 明确返回不支持。

原件专项检查十四次四条件 snapshot、两轮正常时钟、终段驻留、停止像素、reload 和三种退出。原件引用真实系统偏好，合成夹具独立记账。最终干净 head 上重新制包、构建和验收，四组本地门禁及合并后核树记录归本轮 PR。
