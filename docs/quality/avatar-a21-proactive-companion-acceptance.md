# AVA-A21 本机主动陪伴验收

从最新主线 `6b5a85535797109af15d44765c9283f69f6cf93b` 建立独立工作树。交付范围是 M4 的 Mac 本机搭话实验。[Issue #204](https://github.com/lgw2023/U-AETHERIA/issues/204) · [操作说明](../ui-ux/user-flows/proactive.md#ava-a21-本机实验)

## 策略与持久边界

SQLite v15 增加按角色配置、按请求键查询的原操作和独立主动事件账本。设置按当前 Owner、角色、会话与权限/上下文代次核对。归档及撤销角色权限在同一数据库事务中停用设置、结算活动事件。会话归档和 A20 重置结算该会话的旧事件。渲染绑定更换时旧窗口投递身份失效。主动提示自身在会话正文、模型准入、记忆与关系等业务账本上的增量均为零。

Core 以 5 秒周期唤醒，当前绑定的原生 Renderer 每 2 秒声明显示资格，活动租约为 8 秒。Core 单实例每次最多评估一个到期机会，并原子分配全局唯一候选。日常实验频率是 1、3、6 小时。到期后推进一次 UTC 冷却，唤醒时超过 20 秒或缺少到期时的连续窗口租约则结算为错过。系统回拨保留原持久冷却，不重复消耗已处理的到期点。勿扰窗口按当前本机日历重新解释。开放事件的有效期为 90 秒，最近保留 256 条，配置原操作单独持久保存。

主动事件以 `event_id` 贯穿候选、独占领取、原生绘制和结算。普通聊天仍沿用 A4 的表现 `command_id`。主动提示沿用 accepted、started、visual_committed、completed 的呈现语义，必须同时通过非激活气泡文字和原生 PortraitView 实际绘制才提交展示回执。重复读取不重新领取事件。回执不明时查询原事件；Core 或 Renderer 重启会结算失效的窗口投递。手动接管和暂停动作优先于搭话。减少动态时使用静态微笑。

## 本机复现

用项目 Python 3.12 环境，在仓库根执行。验收 Host 使用 127.0.0.1 的合成 Provider。两条 AppKit 验收命令分别使用新的私有输出目录。正式常驻使用签名的 instrumentation 验收包，测试间隔由合成 Host 显式提供。

```sh
export PYTHONPATH=.:spikes/avatar
python3 -B -m unittest m0.tests.test_proactive -v
python3 -B spikes/avatar/pet/proactive_acceptance.py --dsh "$DSH" --output "$OUT/functional"
python3 -B spikes/avatar/pet/proactive_acceptance.py --app "$QA_APP" --dsh "$DSH" \
  --residency --interval 40 --output "$OUT/resident"
python3 scripts/local_checks.py
```
