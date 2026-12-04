# A32 本机中文记忆发现与 Mac 连续选段验收

本轮由 Core 和 SQLite 保存候选、审核、版本、用途授权和 Manifest。本机模型只接收已授权会话中新完成的一条本人原文，返回零条或一条带出处的建议。普通包、隔离状态目录和所有测试输出均放在日常 A30 之外。完整证据留在 Mac。

## 准备本机模型

在 Mac 上找到许可适用的中文指令模型（单文件 GGUF）和可执行的 llama-server。记录实际版本、模型来源和许可，核对模型与程序的 SHA-256。运行程序需支持 Unix socket 形式的 `--host`、`--offline`、`--alias`、`--no-webui` 及非流式的 JSON 响应。在测试输出目录保存仅本机可读的 `local-memory-model.json`。下面五个字段均使用实际值。

```json
{
  "model": "本机模型别名",
  "model_path": "/absolute/path/to/model.gguf",
  "model_sha256": "<模型文件的 SHA-256 小写十六进制值>",
  "runtime_path": "/absolute/path/to/llama-server",
  "runtime_sha256": "<可执行文件的 SHA-256 小写十六进制值>"
}
```

集成专项把此配置复制到它创建的临时 Core 状态目录。普通候选 App 使用其隔离 Core 状态目录里的同名文件。记忆窗口 → 持续认知 → 开启本机发现 → 核对本机完整消息授权，显示将处理的会话、模型、摘要、次数和期限。模型或运行程序变化后需要重新核对。模型缺失时记录对应原因，人工选段仍可独立验收。

## 两项专项

从最终提交运行。以下变量由开发端从本机已有工具、权重和工程路径填入，`EVIDENCE` 指向仓库外的本轮专用目录，`CANDIDATE_APP` 指向仓库外的新候选包。启动器使用 CredentialWindowControl，专项会从本次提交另行编译 Renderer 的 ContextResetControl。

```sh
mkdir -p "$EVIDENCE"
python3 -Bm unittest m0.tests.test_local_model m0.tests.test_full_message_claim m0.tests.test_local_discovery m0.tests.test_local_discovery_migration -v
python3 -Bm m0.tests.local_discovery_integration --dsh "$DSH" --model-config "$MODEL_CONFIG" --output "$EVIDENCE/real-model.json"
python3 spikes/avatar/local_app/prepare.py --node "$NODE" --dsh "$DSH" --art-pack "$ART_PACK" --output "$CANDIDATE_APP"
clang -fobjc-arc -framework AppKit -framework ApplicationServices spikes/avatar/tests/CredentialWindowControl.m -o "$EVIDENCE/CredentialWindowControl"
PYTHONPATH=.:spikes/avatar python3 spikes/avatar/pet/proactive_installed.py --app "$CANDIDATE_APP" --dsh "$DSH" --control "$EVIDENCE/CredentialWindowControl" --selection-sequence --output "$EVIDENCE/native-selection"
python3 scripts/local_checks.py --output-parent "$EVIDENCE"
```

- **真实模型。** 三条合成来源各用独立 Host 状态库和正常限额。令“小周说”的转述保持未入队，核验带周末限定的换行原文、混合消息中独立作息的范围与主题。看到转述被 Core 拦下时，分别记录模型的原始提议数和通过校验数。第三例从另一会话实际发出八次普通聊天，检查待审、接受 v1、允许 v1、纠正 v2、允许 v2、撤权、重新允许和遗忘后的请求与 Manifest。保留每例结果，完整链路失败时记录实际阻断步骤。样本成绩按各自用途和首次运行记录。
- **安装包连续选段。** 使用普通签名的候选包，走 LaunchServices 和可访问性控件。原安装故障三例先跑，预期为拒绝转述、拒绝删限定、允许完整独立陈述，再跑其余十二例。前两次“核对选段”必须各自给出判定，允许的选区逐字保留。校验同一进程、同一会话，记录来源序号、选择范围、控件状态和窗口回执。预览新增 HTTP 与提取尝试均应为零，造源聊天另计。
- **工程与日常安装。** 完成本次改动适用的权限、撤回／冷恢复和既有回归，以及仓库要求的连续 1800 秒常驻。保留最终 SHA、各组退出码、进程与套接字清理结果。候选通过安装验收前，日常版本继续使用 A30。

## 回执口径

分别报告替身和真实模型的发送数、模型提议数、Core 校验数、待审数，以及实际进入聊天请求的准确版本引用次数和去重版本数。将模型时间、采样峰值 RSS、采样数与清理结果按运行分列。Host 测试的普通聊天只使用本机回环。真实模型发现使用 Core 启动的私有 Unix socket。日常资料、原始 SQLite、权重、完整本机跟踪和回退包保留在 Mac。
