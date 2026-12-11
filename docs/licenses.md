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

## R02 增量

WebGL2 适配器、独立姿态求值和候选流程为 Apache-2.0 自有实现。对 LangCore 的双遍性能测量继续位于 `adapters/langcore/`，随原探针依 AGPL-3.0-only 保管。两侧各自运行，正式 LangCore/Cubism/S04/LOCO 原件仍留在已有的本机目录。

DeepSeek 高清立绘和表情板显示 CC BY-NC-SA 4.0 及逐件上游署名。Atlas 三视图记录为公开展示的派生参考，并保留上游声明。R01 素材清单的外部授权分类仍为 `unknown_or_blocked`。实际补绘参考板和提示词在 SSD1 私有保存，授权范围确认后可选用单张参考板提交。R02 新增付费 API 调用、采购、托管运行支出和外部美术生成均为 0。

## R05

Mask Recipe v1、CPU 求值器、WebGL2 分区更新和上半身规划为 Studio 自有实现，沿用 Apache-2.0。S05 规则依据本项目冻结像素工程校验，LangCore 的 AGPL-3.0-only 探针与 Studio 运行入口继续隔离。Chrome、Playwright、OpenCV、Pillow、NumPy、SciPy 与 ffmpeg 使用本机既有安装或锁定环境。实时与验收均在本机执行。DeepSeek 混合来源参考板继续保留在 SSD1。栖光侧视原画、供体、PSD、轨迹、像素样片和带实际原画的补绘交接包保留在 SSD1，脱敏包包含规范、工程代码、合成夹具和摘要。
