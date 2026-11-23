# 窄范围 M0 运行骨架

在仓库根目录操作。需要 Python 3.12 或更新版本。真实 DSH 路线需要 macOS、Node.js 26 和 npm。用私有状态目录，各命令传入同一个短路径，例如在每个终端设置 `AETHERIA_M0_STATE=/tmp/aeth-m0-demo`。目录由 Host 以 0700 创建或复用。

## 启动真实 DSH 和本地合成 Provider

```sh
npm ci --ignore-scripts --prefix m0/runtime
python3 -B -m m0.tests.provider --port 8765
```

在另一个终端启动前台 Host。Core 和 DSH 都由它管理。

```sh
AETHERIA_M0_STATE=/tmp/aeth-m0-demo
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" start \
  --adapter dsh --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js --provider-port 8765
```

再打开一个终端查询和操作。等 `status` 显示 `runtime: ready` 后开始。

```sh
AETHERIA_M0_STATE=/tmp/aeth-m0-demo
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" status
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" submit --id demo-1 '你好'
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" watch demo-1
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" get demo-1
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" cancel demo-1
python3 -B -m aetheria_m0 --state "$AETHERIA_M0_STATE" stop
```

`submit` 返回排队或原 operation 状态。调用方重试同一输入时应保留 `--id`，同 ID 换内容会返回 `id_conflict`。取消只受理当前有 DSH turn 身份的回合，结束后的取消返回 `accepted: false`。CLI 可用 Ctrl-C 或 `stop` 收尾，停止命令等待 Host 关闭监听。状态目录保留业务 SQLite、独立运行时目录和合成工具标记，复测可用新的短目录。

无 DSH 的进程与队列验证使用单独的状态目录和 `start --adapter mock`。Mock 输入 `hold` 可用于在另一终端测试取消。

## 回归命令

```sh
python3 -B -m unittest discover -s m0/tests -v
python3 -B -m unittest discover -s spikes/dsh-runtime -v
python3 -B -m m0.tests.integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
```

第三条在 macOS 启动真实 Host、Core、DSH 及本地合成 Provider，包含三处工具强杀。故障注入只针对回归自身启动的进程和临时目录。D6 探针仍有[独立入口](../spikes/dsh-runtime/README.md)。运行范围、故障语义和证据见 [M0 初验报告](../docs/implementation/m0-runtime.md)。

## M0.1 历史重建

旧 M0 状态目录启动时原地升级至 SQLite v2。新 DSH Session 恢复近期已保存历史，`status` 的 `context` 显示当前快照版本、序号范围、裁剪和 Hash。完整历史由 Core 保存。测试用例覆盖升级失败回滚、角色投影、多工具和独立终态。

```sh
python3 -B -m unittest discover -s m0/tests -v
python3 -B -m m0.tests.context_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
python3 -B -m m0.tests.history_benchmark
```

第二条在 macOS 上以锁定的真实 DSH 和合成 Provider 强杀测试进程，并验证重建。第三条使用实际 v2 Schema 测量 50,000 个合成回合。M0 原有真实 DSH 回归仍可独立运行。[M0.1 合同与初验](../docs/implementation/m01-conversation-history.md)。

## M0.2 按 Session 冷读与预算校准

在仓库根目录分别执行。第一条是 Linux CI 同款 Node 单测。第二条在 macOS 跑真实进程和本地合成 Provider，含 M0.1 的故障回归及实际旧 Session 跨页查询。第三条用锁定的 DSH 持久层独立测量冷读，输出合成数据的指标。两项真实 DSH 命令先执行 `npm ci --ignore-scripts --prefix m0/runtime`。

```sh
node --test m0/tests/test_reconciliation.mjs
python3 -B -m m0.tests.reconciliation_integration \
  --node "$(command -v node)" \
  --dsh m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js
node m0/tests/dsh_history_benchmark.mjs
```

可选的 Tokenizer 校准使用独立 Python 环境，仅读取发布方的固定版本词表并对合成语料本地计数。脚本校验版本和 SHA-256。

```sh
token_dir=$(mktemp -d)
python3 -m venv "$token_dir/env"
"$token_dir/env/bin/python" -m pip install 'tokenizers==0.22.2'
curl --fail --location --output "$token_dir/tokenizer.json" \
  'https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash/resolve/60d8d70770c6776ff598c94bb586a859a38244f1/tokenizer.json'
"$token_dir/env/bin/python" -B -m m0.tests.token_budget \
  --node "$(command -v node)" --tokenizer "$token_dir/tokenizer.json"
```

[M0.2 报告与基准结果](../docs/implementation/m02-context-reconciliation.md)
