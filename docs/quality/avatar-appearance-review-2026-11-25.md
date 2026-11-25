# 宠物外观进度与原生验收入口

**日期：** 2026-11-25（Asia/Shanghai）  
**审查基线：** `eb85fd32d534809b968b8e726535416e9e1d1285`（PR #55 合并后）  
**本轮状态：** 入口已实现，macOS CI 执行待记录；原画视觉结论仍待审阅。

## 1. 当前实际进度

| 工作线 | 已有证据 | 当前待完成 |
|---|---|---|
| DeepSeek P0 原画与动作 | 已审计精选包；四向行走、休闲、工作、等待、八表情；PR #54 真实包 Mac 回归和会话联动 | 原画的小窗口构图、头饰/脸部、透明边缘、脚底和左右差异逐项审阅 |
| 原生动作可靠性 | PR #55 的 8 组 AppKit 合成测试；DeepSeek 专属 4510 ms 时序；原生赋值 trace、取消、镜像、裁切和 1000 轮缓存复用 | 独立 WorkshopPlayer 数小时真实驻留 |
| 栖光 P1 | 正式女性参考来源和设计规格已明确 | 女性母版、正式八表情、跨形态素材、建模及引擎验收 |
| 八模型扩展 | 保留现有精选包成果 | 新设计与动作补齐暂停 |

PR #54 的原素材吃饭起点 **0 / 374 / 738 / 1104 ms**、结束 **4528 ms** 属于该 PR 的目标 Mac 实测。PR #55 的 1000 轮测试使用合成像素；本报告不将两者改写成本轮新跑出的原画视觉或两小时驻留结论。既有证据见 [PR #54](https://github.com/lgw2023/U-AETHERIA/pull/54)、[PR #55](https://github.com/lgw2023/U-AETHERIA/pull/55) 与[原生回归记录](avatar-workshop-native-regression-2026-11-25.md)。

## 2. 本轮实现

### 原画审阅册

[`workshop_visual.py`](../../spikes/avatar/pet/workshop_visual.py) 读取已有审计和 SHA-256 固定的 DeepSeek 素材，经实际 `WorkshopPlayer` 选择图像，再由与 `PetWindow` 共用的 `PortraitView` 绘制。

- **41 场景 / 164 PNG：** 待机 1、半身表情 8、七个片段的 32 个帧位置，每场景提供浅/深背景 × 1×/2×。
- **186 × 248 逻辑点：** 输出 186 × 248 与 372 × 496 像素；放大的是离屏绘制密度，视图几何保持不变。
- **完整来源记录：** manifest 保留素材哈希、动作顺序/时长/镜像、输出图哈希、源码提交和环境。
- **人工结论：** 离线 HTML 支持逐场景结果、观察备注和 JSON 导出；初始 `visual_status` 为 `pending`。

对应 ART-QA-02/03/04/05/06/13 的图像观察部分。实际屏幕 backing scale、动态切换过程与节奏需在窗口补验。原始图稿不改写，不在 Git/CI 放入私人原画。

### 独立工坊驻留

[`workshop_residency.py`](../../spikes/avatar/pet/workshop_residency.py) 复用真实 AppKit 桌宠和隔离 Host/Core，不借用 Live2D Web/Metal 的历史驻留证据。

预热全部帧和表情后开始墙钟测量；循环完整动作、静态保持、打断、隐藏恢复、减少动态和暂停恢复。逐场景 drain 原生 trace，核对序列连续、旧帧不再覆盖、缓存不再增长，收尾确认无活动计时器和受保护 Core 行不变。每 5 秒只读取本次 Renderer 的进程 CPU/RSS；资源结果描述实际观测值。记录以 JSONL 流式保存，失败和中断也保留 summary。

原画入口默认 7200 秒；本轮 CI 使用显式合成输入、120 秒墙钟区间。至少执行一轮完整场景，并完成当前场景，因此实际时长可略长于请求值。

本轮实际取证发现 CI 机器 `system_reduce_motion=true`，桌宠正确禁止六个动态片段。原画路径保留系统实际值；合成 CI 显式使用仅作用于测试进程、仅编入 instrumentation 的 `--fixture-system-reduce-motion off` 完成播放驻留，并另用 `on` 验证拒绝路径。原始设置与有效测试输入分别记入报告。该夹具不写系统偏好。

### 文档进度同步

已更新[外观总览](../art-direction/README.md)、[交付计划](../art-direction/delivery-plan.md)及[独立演进说明](../art-direction/independent-evolution.md)：去除字面量 `\n`、已撤下几何稿、动作仅菜单触发等旧状态，明确 DeepSeek P0、栖光 P1 与当前冻结范围。

## 3. 本轮执行记录

| 检查 | 状态 | 记录 |
|---|---|---|
| Python 纯逻辑回归 | Pending | 待候选提交执行 |
| 生产 / instrumentation AppKit 编译 | Pending | macOS CI |
| 原有 WorkshopPlayer 8 组 | Pending | 本轮重新执行 |
| PortraitView 几何、alpha、镜像和离屏密度 | Pending | 合成像素夹具 |
| 41 场景原生审阅册 | Pending | 合成工具回归，视觉状态保留 pending |
| 120 秒原生工坊驻留 | Pending | 合成输入；请求与实际秒数分别记录 |
| 真实原画审阅 / 两小时驻留 | Planned | 目标 Mac 私有输出 |

## 4. 目标 Mac 执行

`AUDITED_PACK` 指向完整已审计精选包；两个输出变量各指向仓库外尚不存在的新目录。

```sh
python3 -B spikes/avatar/pet/workshop_visual.py \
  --pack "$AUDITED_PACK" --output "$PRIVATE_VISUAL_OUTPUT"
open "$PRIVATE_VISUAL_OUTPUT/index.html"

python3 -B spikes/avatar/pet/workshop_residency.py \
  --pack "$AUDITED_PACK" --seconds 7200 --output "$PRIVATE_RESIDENCY_OUTPUT"
```

检查重点按[DeepSeek P0 计划](../art-direction/deepseek-primary-asset-plan.md)逐项记录：脸部/头饰不误裁；浅深背景无异常边缘；脚底与全身/半身比例可读；四向镜像正确；动作结束和中断自然。修订只针对观察到的具体问题。完成后将非图像结论、对应源码提交、素材哈希和实际驻留时长回填本报告，图像与完整日志保留在本机私有目录。
