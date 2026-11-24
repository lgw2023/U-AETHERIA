# macOS L1 本机感知预览

在图形登录会话中从仓库根目录运行。需要 Xcode 命令行工具、Python 3.12。普通 Host 保持感知关闭。以下命令打开大小为 186 × 248 逻辑点的桌宠并启动独立 Core。首次运行四项授权均为空。

```sh
ROOT=$(mktemp -d)
python3.12 -B spikes/avatar/pet_window.py --state "$ROOT/pet" --core-state "$ROOT/core" \
  --start-host mock --perception-preview
```

在爪印菜单选“本机感知设置”，逐项选择前台应用、空闲时间、窗口元数据或指定窗口标题。也可用下列命令打开同一个原生设置窗口，或紧急暂停。只有由 Host 启动的设置窗口持有申请授权的私有管道。

```sh
python3.12 -B -m aetheria_m0 --state "$ROOT/core" perception-settings
python3.12 -B -m aetheria_m0 --state "$ROOT/core" perception-pause
python3.12 -B -m aetheria_m0 --state "$ROOT/core" status
```

窗口允许规则需要准确的应用 Bundle ID 和窗口 AX 标识。试验夹具使用 `org.uaetheria.perception-fixture-a` 与 `fixture-main`。前台焦点来自其他窗口、身份未知、焦点在文本输入框中或命中排除规则时，Helper 抑制该窗口。窗口功能受 macOS 辅助功能权限约束，状态可在设置中查看。系统权限检查不会弹出授权请求。

单独授权空闲时间时，Helper 只读取所在登录会话的输入时间差。添加敏感应用排除项后，如需继续测量空闲，须另有有效的前台应用授权以执行排除检查。撤销这项依赖后，Core 保留空闲授权并抑制采集。查看、暂停、撤权均在本机完成。

前台应用以 NSWorkspace 事件为主。独立 Host 可选 `--perception-interval`、`--perception-idle`（秒）、`--perception-ttl`（毫秒）。当前试验分别使用 5 秒、30 秒和 15,000 毫秒。设置每次授权 30 分钟，暂停不会延长有效期。Core 的临时缓存上限为 32 条。采样周期、期限、授权提示属于 OD-007 / OD-027 的待审试验参数。

## 复现

```sh
python3.12 -B -m unittest m0.tests.test_perception m0.tests.test_perception_host
npm ci --ignore-scripts --prefix m0/runtime
OUT=$(mktemp -d)
python3.12 -B spikes/perception/probe_permissions.py --output "$OUT/tcc.json"
python3.12 -B spikes/perception/macos_trial.py --state "$OUT/core" --output "$OUT/l1.json" \
  --node "$(command -v node)" --dsh "$PWD/m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"
```

实机试验等待操作者在设置窗口授权，记录两个自有窗口的切换延迟，经真实 DSH 完成一条手动对话，然后分别重启 Helper、Core 和 Host 并验证暂停、撤权。测试 Host 在继承管道内将样本缩减为夹具是否匹配、类别、版本和时间戳。JSON 保留数值和状态。TCC 对照程序通过 LaunchServices 启动，只查询测试夹具自己提供的单一窗口编号。

渲染成本对照连接已在运行的预览 Host。分别在关闭和授权状态运行，`--backend` 可取 `web`、`metal`。变量沿用 [M2.1 运行说明](../avatar/pet/README.md)。每项采集真实 AppKit 隐藏和可见两个阶段；Web renderer 资源计入其 WebKit 服务。

```sh
python3.12 -B spikes/perception/pet_cost.py --core-state "$ROOT/core" --backend web \
  --model "$MODEL" --libs "$AVATAR_LIBS" --output "$OUT/web.json" --samples 20
```

真实睡眠和快速用户切换可在有效授权下运行 `lifecycle.py sleep`、`lifecycle.py session`，分别传入 `--state`、`--output`。采样启动后执行对应系统操作并返回原会话。有效 grant 应取得新租约。如果授权在睡眠期间到期，使用 `expired_wake.py --state ... --output ...` 核对内核睡眠、powerd 完整唤醒、各 grant 到期时间与已退出的 Helper。解锁前可有多次 DarkWake。

`scoped_trial.py` 与 `macos_trial.py` 使用相同参数，使用已停止 Host 的同一个私有状态目录。先由操作者允许合成窗口并逐项授权，再验证受限元数据、标题、空闲状态、前台应用退出，以及用户撤权后重送的单个真实合成窗口回调。测试管道只允许重送已撤权且来源为专用合成夹具的样本。

四项授权仍有效且桌面处于解锁状态时，可在同一隔离安装运行合成应用排除对照。测试先核对夹具窗口的四个有效状态，再在原生设置临时排除该夹具，结束时恢复原规则。每个阶段只在夹具确认自己位于前台时读取 Core 状态。第二个合成进程确认自己没有 Bundle ID；三个依赖应用身份的类别应被抑制，独立授权的空闲采集应继续。试验只保存布尔值和类别状态。若安装中已经有该夹具的排除规则，命令会退出并保留用户选择。

```sh
python3.12 -B spikes/perception/filter_trial.py --state "$OUT/core" --output "$OUT/filters.json"
```

全部类别都处于 off 或 revoked 时，为上述命令添加 `--settings-only` 可单测原生设置的规则增删。这个入口保持四项授权的原状态，检查采集进程数始终为零。
