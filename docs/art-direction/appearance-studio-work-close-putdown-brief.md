# 外观工作室工作装完整动作接入 R03

[Issue #150](https://github.com/lgw2023/U-AETHERIA/issues/150) 接续 [PR #149 的原生样本](https://github.com/lgw2023/U-AETHERIA/pull/149)。在[外观工作室](../../spikes/avatar/art-preview/studio-preview.html)的工作装下分别保存“合书”和“合书至空手”。基础装继续支持单图与完整包。

完整工作装沿用[原生准备器](../../spikes/avatar/pet/qiguang_joined_work_sample.py)的双索引、十四份 PNG 与[已验收时间线](qiguang-work-close-putdown-brief.md)。导入、选入、停止、完成及活动减少动态均进入空手 W01。播放从 WP01 起步，在 660 至 1200 ms 显示 WP03，在 2460 至 2820 ms 显示 W01。手选或隐藏终止当前播放。导入期间冻结旧画面，核验及解码成功后提交候选。

应用请求固定候选来源、profile、代次与入口。W01 首帧送达后保留旧确认，随后匹配的确认才更新当前使用。旧确认持有的图片随最后一个引用释放。

本机专项采集 17 对静态画面与页面记录、四条件完整播放、一次重播、两种旧样本兼容播放、切换与控制证据。最终提交重新制包验收，四组本地门禁和合并树核对记入当前 PR。

[本机复现步骤](prompts/appearance-studio-work-close-putdown-local.md) · [质量 MD](../quality/appearance-studio-work-close-putdown-r03.md) · [质量 JSON](../quality/appearance-studio-work-close-putdown-r03.json) · [最终交付回执](https://github.com/lgw2023/U-AETHERIA/pull/151)
