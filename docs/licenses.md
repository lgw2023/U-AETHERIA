# 许可证、来源与费用

| 范围 | 来源与分发范围 |
|---|---|
| Studio 自有工具、规范和浏览器工坊 | 独立实现，沿用主项目 Apache-2.0 软件许可证。输入兼容性基于 PNG、PSD、ZIP、JSON Schema 和自有 Recipe。前序 `lab/pack.py`、`prepare.py`、`inventory.py` 为研究工程附带脚本，公开包未确认有可独立再许可的逐文件授权，本轮未复制这些实现 |
| WideFixture | 前序项目的四张原创合成图片，逐件哈希复用，公开范围限本轮脱敏复核 |
| TallFixture | 本轮原创几何夹具，生成脚本随工程，合成图标注 CC0-1.0 |
| LangCore | Misakago/langcore-live2d-studio 固定 eaae129613270f9d811737a6b4c8d323fce856e2。其源码、前序实验改动及本轮配套性能探针保留 AGPL-3.0-only。独立 Studio 编译器不导入 LangCore 代码 |
| C03、DeepSeek、S04 | 正式模型、原画、裁片、遮挡补绘、私有坐标与帧、轨迹、SDK 和运行二进制留本机。DeepSeek 精选包每件仍遵循逐件来源和本地审查限制。不输出第三方示例角色或 LangCore 大肥鱼模型 |
| Python | `requirements.txt` 固定 Pillow、NumPy、psd-tools、jsonschema 和传递依赖。运行采用库原有分发许可。归档交付源码与文档，可由 uv 安装依赖 |

新增付费 API 调用 **0**。SDK、许可证、托管计算和外部服务购买 **0**。本轮生成 0 张正式角色补绘，Gemini 任务在本机整理。素材清点与动态验收均使用已获准的本地文件和工具。
