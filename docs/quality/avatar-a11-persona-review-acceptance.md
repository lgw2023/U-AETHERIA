# AVA-A11 原生人格管理与成长建议审核

在 macOS 快捷聊天中选中角色，点击 **角色人格…**。窗口标题带目标 ID。角色的各会话共享人格和草稿，编辑后聊天仍沿用原绑定。首次打开空白 v1 可见各字段未设置。**当前人格** 使用 Core 的字段分组、策略与锁状态。保存时值和适用场景均须非空，Core 校验二者组成的 JSON 经 ASCII 转义后的总长度，上限 240 字节。

## 从观察到人工审核

1. 在两个独立回合各发送一次“我观察到你先给短结论再解释”。打开 **角色记忆**，分别选择两条用户消息并提取。等同一待审候选显示两处来源后点击接受。已接受版本的来源固定。
2. 打开 **角色人格… → 成长建议 → 选择记忆**，选择角色本人的有效版本，查看内容、权限版本及来源位置。点击 **允许此版本用于成长评估**。本机 growth-zh-1 校验原始断言、独立回合和证据消费记录。窗口显示 Core 的实际结果。
3. 核对建议的变更前后、场景、理由和来源。点击 **保存编辑并保留待审** 后，重新选择候选方可接受或拒绝。接受创建新版本，拒绝保留审核记录和消费记录。
4. 在 **版本与控制** 查看差异，预览目标版后确认回滚。回滚生成带父版本和恢复来源的新版本。Core 按当前证据资格投影历史和当前值。锁与暂停写入控制记录，维持当前人格版本。字段锁约束候选接受与候选编辑，手动编辑仍可执行。解除暂停后沿用既有普通 Host 人工流程。

## 恢复与上下文

本机草稿按 Owner/Character 分目录保存。先持久化原请求再派发。控制恢复使用原键和原 change，随后读取当前锁、暂停、人格及涉及的候选。评估恢复使用原记忆、许可和人格版本。版本变化时先核对当前内容，重新评估须再次选择和许可。候选空页若有下一游标可继续翻页。读取由窗口操作及操作结算触发。

本机 `--cognitive-context-preview` 使用真实 DSH 和 loopback 合成接收方。按 operation、turn_id、角色及会话连接 conversation_turns 与 context_builds，读取当时的 cognitive_manifest。将其版本、字段和来源与 AppKit 及接收正文核对。普通编辑保留在途回合起始快照，来源失效触发硬撤回。A7/A9 仍沿用各自的发送类别。OD-001、GROW-001 首发优先级以及公共与跨平台契约保留原决策状态。

## 本机复现及证据

在已登录的 macOS 图形会话使用本机 Node、锁定 DSH 和 Python 3.12。原生探针通过实际 AppKit 控件、窗口元数据及自有赋图摘要取证。原始消息、请求、数据库和原生日志存放在私有目录。

```sh
export PYTHONPATH="$PWD:$PWD/spikes/avatar"
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
OUT="$(mktemp -d /tmp/ava-a11-evidence-XXXXXX)"
for mode in functional review correction cold resident; do
  caffeinate -di python3.12 -B spikes/avatar/pet/persona_review_acceptance.py \
    --dsh "$DSH" --mode "$mode" --output "$OUT/$mode" || break
done
python3 scripts/local_checks.py
```

专项的 summary.json 记录代码版本和平台。functional 目录按 operation 保存回合核对，first.jsonl、native.jsonl、received.json 和 core.sqlite 可追溯原生操作及服务端结果。cold 记录 Unknown 冷对账，resident 的 preflight.json、resources.jsonl、window-links.json 和 persona-samples.json 用于核对同进程、同窗口、时间、并发和退出清理。合并 PR 记录最终实测和门禁退出码。

## 已核对的本机结果

在 macOS 26.5.1 arm64、Xcode 26.6、Python 3.12.13 与 DSH 0.2.2-rc.5 上，新建角色尚无会话时显示空白 v1。丢失手动编辑回执后，Core 和 Renderer 重启，原键回放后显示第二客户端写入的 v3。清除字段得到 v4；锁定后手动保存得到 v5。两来源建议编辑后仍待审，接受生成 v6。审核增量为零次模型请求。

两个会话分别绑定 v6、v7。按回合核对的两条来源 ID 同时出现在 AppKit 建议和持久 Manifest 中，本机接收的字段、场景及版本匹配。普通编辑期间原回合仍正常完成。A5 纠正及停止使用分别撤下在途前缀，迟到终态被丢弃；延迟返回的历史读取也未恢复失效字段。冷启动时 DSH 已持久化旧终态，Core 留下 Unknown、Failed 两条终态记录，同一输入只发送一次。correction.json、final-manifest-links.json 与各组 summary.json 保留逐项核对结果。长时资源及最终提交见关联 PR 的脱敏实测记录。
