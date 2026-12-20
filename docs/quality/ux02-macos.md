# UX-02 快捷聊天验收

## 保存边界

聊天模型生成回复时，本轮提取尚未执行。普通路由说明无法读取长期记忆。已获角色记忆授权时，根据当前会话、授权期限和上下文代次选择提示，区分自动保存有条件开启、候选需审核和没有自动保存依据。只看本条等受限输入不携带此设置。提供方收到固定说明，历史消息中不包含保存设置、授权对象或本机回执。

快捷聊天在当前授权、会话和上下文代次下，核对最近 20 个已完成且未撤回、未被抑制的回合。等待提取与候选待审分别显示。保存状态来自有效版本，保留原有查看、撤回、冲突处理和文字聊天授权提示。未覆盖的旧页或已撤权的回合不补猜状态。聊天记录、保存结果和下次能否召回是三件事。

## 可重复检查

在 macOS 上使用 Python 3.12、Node 和锁定的完整 DSH 包。设置仓库外的空证据目录和本机已校验的 MemoryEncoder 目录。以下命令只调用回环合成服务。

```sh
export PYTHONPATH="$PWD:$PWD/spikes/avatar:$PWD/m0/tests"
export DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
python3 -B -m unittest m0.tests.test_natural_chat
node --test m0/tests/test_live_transport.mjs
python3 -B spikes/avatar/pet/live_memory_acceptance.py --chat-boundary --dsh "$DSH" --output "$OUT/edge"
python3 -B spikes/avatar/pet/live_memory_acceptance.py --dsh "$DSH" --output "$OUT/a9"
export AETHERIA_UNIFIED_GATEWAY=1 AETHERIA_SCHEMA_PIPELINE=1 AETHERIA_SCHEMA_V2=1
for suite in natural_chat_integration daily_memory_integration memory_policy_integration
do
  python3 -B -m "m0.tests.$suite" "$DSH" || exit 1
done
```

边界专项以长回复撑满窗口，主动上翻选中文字，确认下一条不会把阅读位置拉走。回到最新后用完最后一次额度，检查发送禁用、回执可见、视口到底。重启后再次检查耗尽状态，再切换授权查看原回合依据。A9 在本机 DSH 准备历史候选，再用当前自然聊天路由检查审阅、纠正、撤销、重启和授权切换。

## 真机复测

使用独立资料和合成对话。不开角色记忆时询问能否跨会话保留偏好。在单独的测试资料中开启日常自动保存，先陈述单一偏好，再询问保存情况。分别核对窗口、候选、有效版本和原始消息。连发改写请求及限制条件，逐组对照第二次请求的历史与独立输入、SSE 终止原因、SQLite 原文和原生窗口。按内容和格式同时满足计成功，单纯答应、遗漏信息均计失败。只公开去标识的窗口缩略图与摘要。
