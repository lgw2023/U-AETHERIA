# AVA-A10 原生角色创建与基本资料编辑验收

## 操作与数据边界

首次打开快捷聊天时只需连接本机 Core。通过 **新建角色…** 保存名称、简介和语言，按返回 ID 选中新角色，点击 **新建会话** 后发送消息。选中其他角色后，**编辑资料…** 使用选择框中的角色 ID，发送消息仍使用当前绑定的会话。只有绑定会话或新建会话才会改变该关联。

Core 校验原始输入的 ASCII JSON 编码长度，扣除外围引号后，名称、简介、语言分别上限 80、1200、24 字节。名称和语言须含非空白内容，Core 保存时去除首尾空白。简介内部换行保留。AppKit 等待组字提交，⌘S 保存。资料操作独立于对话生成与记忆提取。

每次派发前，Renderer 在桌宠私有状态目录的 `profile-drafts/<owner>/<character 或 create>` 原子保存请求键、原始字段、目标和预期资料版本。关闭窗口时保存草稿。重新打开相同目标时恢复未决操作，或重新读取权威资料并核对草稿版本。断连可通过原键重试。窗口修订号和目标 ID 共同约束异步回调。创建和编辑完成后按当前权威资料刷新角色列表与标题。

迁移 009 将原操作结果和摘要存入 Owner 作用域的独立账本。创建角色、资料、两个角色相关 Actor、初始 Persona v1 和回执共用一个 SQLite 事务。编辑推进资料版本，保留权限版本和 Persona 版本。重放取回原结果后重新读取当前资料。真正版本冲突保留草稿，展示当前资料，用户可采用权威版本或以其为基线继续编辑后保存。

## 本机复现

使用项目固定的 DSH、本机 Node、Python 3.12 及仓库外私有目录。在已登录的 macOS GUI 会话运行。夹具只读取自有 AppKit 窗口状态和赋图数据，使用本机合成接收方。

```sh
export PYTHONPATH="$PWD:$PWD/spikes/avatar"
DSH="$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
OUT="$(mktemp -d /tmp/ava-a10-evidence-XXXXXX)"
python3.12 -Bm unittest m0.tests.test_profile_receipts m0.tests.test_identity_conversation spikes.avatar.tests.test_quick_chat
for mode in a7 a9 resident; do
  caffeinate -di python3.12 -B spikes/avatar/pet/character_editor_acceptance.py \
    --dsh "$DSH" --mode "$mode" --output "$OUT/$mode" || break
done
python3 scripts/local_checks.py
```

| 验证 | 核对内容 |
| --- | --- |
| 身份与事务 | 两个数据库连接竞争同一创建键，同键内容差异拒绝。回执插入故障回滚创建和编辑。v8 升级失败恢复 v8，重试成功。 |
| 领域保持 | 建立有历史、已接受记忆、成长候选、字段锁及暂停状态的角色，比较其作用域内的完整行与历史，核对权限、Actor、模型与衣装引用。普通和认知预览构建采用新资料。 |
| AppKit 短测 | 空库建角、组字和换行、非法输入、双击、持久回执丢失，Core 与 Renderer 重启恢复，未绑定会话编辑及两轮聊天。再创建同名角色并按 ID 核对归属。 |
| 并发与断连 | 关窗重开恢复草稿，第二客户端提交后读取冲突版本，再测试保存时发生的竞争。延迟回执时切换角色，恢复原操作后核对较新的权威版本。 |
| A7／A9 | 比较本机 HTTP 接收端实际收到的两轮资料，核对旧回合绑定元数据及新回合的资料版本。A9 第二轮采用原角色已审核记忆。建角及保存期间接收方增量为零。 |
| 可见常驻 | 短预检核对桌宠在当前 Space、可见无遮挡、赋图摘要及 Core 回执。资料窗打开后连续采样至少 1800 秒，关联窗口号、Renderer、跟随轮询和资源，核对空闲资料请求、缓存、并发和退出清理。 |

## 私有证据索引

`summary.json` 记录运行代码、平台及结果。每个专项输出的 `first.jsonl`、`native.jsonl`、`preflight.json`、`received.json` 和 `core.sqlite` 可复核原生恢复、按 ID 选中及接收端正文。常驻另存 `resources.jsonl`、`window-links.json`、`editor-samples.json`。最终四组门禁的 `summary.json` 含前后 Git 状态与退出码。合并 PR 记录实际提交、起止时间、资源和脱敏证据索引。

本阶段实测范围是 macOS 私有 IPC 与本机合成接收方。跨平台 UI 和公共契约仍按 ID-001 单独跟踪。A9 已停用的真实试航配置独立保留。
