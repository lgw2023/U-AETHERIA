# Spike A 陪伴 DSH 与本机 IPC

在仓库根目录运行。Python 3.12 或更新版本，macOS 或 Linux。夹具使用标准库和临时目录。

```sh
python3 -B -m unittest discover -s spikes/dsh-runtime -v
```

夹具拓扑为 Host → Core → Companion DSH fixture，另起独立的工作 DSH fixture。Host 用私有管道控制 Core，Core 独占 operation SQLite 写入，DSH 夹具单独保存工具执行回执。身份、scope 和版本握手用于该原型。HTTP loopback 和 UDS 对比测试使用临时监听地址。

## 实际 DSH 与本地合成 Provider

需 Node.js 和 npm。命令安装固定的 DSH CLI 到独立临时目录。探针为两个实际 DSH 进程分别建立 HOME、DSH_HOME、配置、工作目录和随机 loopback 端口。SDK 通信直接经过上游 stdio JSON-RPC。Provider 只返回合成文本和已知工具输入，真实审批由 DSH 处理。探针启动时构造子进程环境，使用合成凭据和本地 endpoint。

```sh
spike_cli_dir=$(mktemp -d)
npm install --prefix "$spike_cli_dir" --ignore-scripts --no-audit --no-fund @deepseek-ai/dsh@0.2.2-rc.5
python3 -B spikes/dsh-runtime/probe_dsh.py \
  --node "$(command -v node)" \
  --dsh "$spike_cli_dir/node_modules/@deepseek-ai/dsh/lib/bin.js"
```

另可使用固定的 PyPI SDK 与同版本 runtime wheel 复现公开 Python API 的会话 smoke。此次在 Apple Silicon 上运行。

```sh
spike_sdk_dir=$(mktemp -d)
python3 -m venv "$spike_sdk_dir"
"$spike_sdk_dir/bin/python" -m pip install 'deepseek-harness-sdk==0.2.2rc2'
"$spike_sdk_dir/bin/python" -B spikes/dsh-runtime/probe_sdk.py
```

正常完成时，实际运行探针输出 JSON 摘要。实时文本与 turn cancel 的观测值会原样保留。临时运行数据由 Python 清理，两个安装目录可在复测后移除。结果、复测门槛与版本见 [Spike A 验证报告](../../docs/spikes/spike-a-results.md)。

## 第二轮真实运行时桥接

用上面的 npm 安装命令取得相同 CLI，再运行以下集成断言。macOS 采用 Node.js 26.3.0 和 Python 3.12.13 验证。脚本检查固定 CLI 版本，在私有 socket 上加载自有 Cordis 插件，使用本地合成 Provider 和临时工作目录。运行期间会 SIGKILL 脚本自己启动的测试进程。

```sh
python3 -B spikes/dsh-runtime/probe_bridge.py \
  --node "$(command -v node)" \
  --dsh "$spike_cli_dir/node_modules/@deepseek-ai/dsh/lib/bin.js"
```

输出为脱敏 JSON。场景包含暂停 Provider、按完整身份打断、排队输入保留、工具阶段取消及三处强杀。Core 的测试数据库、物理会话记录与合成副作用文件会随临时目录清理。协议和结果见 [第二轮报告](../../docs/spikes/spike-a-round-2.md)。
