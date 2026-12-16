# U-AETHERIA Avatar Studio R09

独立角色资源生产实验。Recipe v1 记录素材身份、像素归属、层级、绑定、语义动作和 Renderer 映射。CLI 与浏览器工坊调用同一编译器。标准及边界见 [Recipe v1](docs/recipe-v1.md)，R03 专项见 [R03 验收](docs/r03-acceptance.md)，R02 基线见 [R02 验收](docs/r02-acceptance.md)，原始基线见 [R01 验收](docs/acceptance.md)。

[R13 转身阶段记录](docs/r13-turn.md) 提供独立的连续 yaw、落脚和双靴实绘复跑。

[R14 双向 90° 转身试片](docs/r14-turn.md)提供三个关键视角的注册、全身网格、实际控制和验收范围。

R 系列优先推进[Q 版共用动作与多角色对照](docs/shared-motion.md)。新增角色通过 Recipe 和动作绑定接入。栖光与蓝色大肥鱼用作回归样本。

[蓝色大肥鱼正面分层与连续待机](adapters/feiyu/README.md)复用通用工具，提供私有样本的本机复跑与离线审阅。

## 从空目录复建合成验证

需要 Python 3.13、uv 和这个提交或复核 ZIP。两体型输入和 Recipe 已随工程提供。首装从 Python 包索引获取固定依赖，已有对应 uv 缓存时可加 `--offline`。编译、测试和本地预览不访问外部模型服务。

```sh
uv venv --python 3.13 .venv
UV_CACHE_DIR="$PWD/.cache/uv" uv pip sync --python .venv/bin/python requirements.txt
mkdir -p out/tmp
TMPDIR="$PWD/out/tmp" .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m studio inventory fixtures/wide/WideBody.png
.venv/bin/python -m studio validate fixtures/wide/recipe.json
.venv/bin/python -m studio compile fixtures/wide/recipe.json --out out/wide-a
.venv/bin/python -m studio compile fixtures/wide/recipe.json --out out/wide-b
diff -rq out/wide-a/current/ out/wide-b/current/
.venv/bin/python -m studio compile fixtures/tall/recipe.json --out out/tall
.venv/bin/python -m studio serve
```

打开 [工坊](http://127.0.0.1:18960/)，在素材栏选择两个夹具。点击部件可查看绘序、边界、枢轴和网格，切换浅底或深底检查轮廓。上方可查看原画、中性重建和差分，下方可选择通过静态门禁的动作样例并恢复中性。[WebGL2 实验](http://127.0.0.1:18960/realtime) 使用同一编译包，分别验证逐帧求值、绘制和停供帧。导入 ZIP 时将 `recipe.json` 和 Recipe 引用的源文件放在 ZIP 根目录对应路径。导出按钮提供当次 Recipe 和 JSON 验收报告。

`inventory` 接受 PNG、PSD、ZIP，按文件计算 SHA-256。PNG 返回 Alpha 边界和枢轴候选，PSD 返回图层边界和名称语义候选。输入路径以 Recipe 同目录为根，也可在 CLI 中通过 `--inputs` 指定。工坊仅监听 loopback，可用 `--catalog /path/to/recipe.json` 选择额外已获准素材。

## 本机专项

```sh
.venv/bin/python scripts/local_checks.py --cpu-only
.venv/bin/python scripts/local_checks.py --browser-python "$STUDIO_BROWSER_PYTHON"
```

专项脚本使用 Node.js 内置测试运行器。浏览器组需要有 Playwright 及 Studio 锁定依赖的 Python、已安装 Chrome。它启动独立 loopback 端口并写入当前提交、退出码、两次完整编译的散列和浏览器证据。主项目的合并检查仍由主仓库保管。

## 正式素材的本机复建

选择新的 SSD1 私有输出目录。C03 用前序已验收工程、冻结 E02 和 PSD。DeepSeek 用主仓库的 `spikes/avatar/deepseek_sources.json` 和核验后的精选 ZIP。

```sh
mkdir -m 700 -p private
PYTHONPATH=. .venv/bin/python scripts/c03.py "$SPIKE" private/c03-review
PYTHONPATH=. .venv/bin/python scripts/deepseek.py "$DEEPSEEK_ZIP" "$DEEPSEEK_MANIFEST" private/deepseek-review
.venv/bin/python -m studio serve \
  --catalog private/c03-review/input/recipe.json \
  --catalog private/deepseek-review/input/recipe.json
```

使用前序 LangCore 工程的 Python/Playwright、已安装 Chrome 和本机 Metal 参照入口复跑 GPU 与性能验收。前序工程的证据文件由本轮另写目录。

```sh
.venv/bin/python -m http.server 18961 --bind 127.0.0.1 --directory private/c03-review/host
```

在另一终端串行运行以下命令。执行第二条前结束第一条的浏览器测试。

```sh
"$SPIKE/.venv/bin/python" tests/workshop.py
"$SPIKE/.venv/bin/python" adapters/langcore/verify.py "$SPIKE" \
  --neutral private/c03-review/packages/current/neutral.png --out evidence/langcore
```

实验脚本与报告保存在独立仓，正式资产和 GPU 图像留在 SSD1。许可来源见 [许可证与分发](docs/licenses.md)。

[R04 离线双向步态与真实腿链形变验收](docs/r04-acceptance.md)记录冻结 profile、私有素材依赖和原生与 WebGL2 复跑命令。


[R05 实时遮罩与全身运动验收](docs/r05-acceptance.md)包含 S05 实时入口、冻结轨迹复跑及实用速度试验。角色空间遮罩使用 [Mask Recipe v1](docs/mask-recipe-v1.md)。上半身登记见 [图层契约和补绘交接](docs/r05-upper-body.md)。

[R09 栖光双向全身 D36 验收](docs/r09-acceptance.md)记录本机真实注册、双向预览与常驻复跑入口。
