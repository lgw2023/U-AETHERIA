# 独立外观预览器 v0.2 复核记录

**日期：** 2026-11-24 · **范围：** PR #43 的 `spikes/avatar/art-preview/` 与关联制作说明。

**已执行版本：** `9427a9eff8eb3a5f81f5747bf605e893b52f7753`。证据：[Avatar CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45384857962)、[文档契约 CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45384857980)、[浏览器执行记录快照](evidence/avatar-art-preview-2026-11-24.json)。

本轮修复初始预览器的 SVG 类名赋值方式，并把图稿查看、尺度、停止和减少动态做成可复现的独立工具。几何测试稿只用于检查控件；候选图通过本地导入查看，未修改公共源码资源边界。

## 1. 变更与检查对象

- SVG 使用 `setAttribute("class", …)`；面部有独立肤色，闭眼有实际眼线，嘴形使用 SVG 路径属性。
- 固定 3:4 画布：186 × 248 / 372 × 496 CSS px；脚底点 (.5,.92)，安全区 .04–.96，背景和参考线不随角色演出移动。
- 默认静止；显式播放/停止、单次/循环、手动与系统减少动态；隐藏页面时停止演出，明确停止不会因改选或可见性恢复而重启。
- 本地 PNG/WebP/JPEG 与 4 × 2 表情板；保持长宽比及透明留白，失败保留此前图稿，迟到的图片加载不能覆盖更新选择。
- 选项可用键盘操作；导出 JSON 包含来源名称/尺寸、布局、表情、画布、背景、播放与动态偏好。

## 2. 当前执行证据

| 检查 | 环境 / 结果 |
|---|---|
| 纯逻辑回归 | 本地 Node v24.22.3 与 CI Node v22.23.5：6 / 6 通过 |
| JavaScript 语法 | app.js、preview-core.js、browser.test.cjs 检查通过 |
| 浏览器回归 | Linux runner，Chromium 151.0.7922.34 / Playwright 1.62.1 / Node v22.23.5；8 / 8 通过，未跳过场景 |
| 本机浏览器 | 系统 Chromium 启动被执行环境的 socket 限制阻止，没有本机浏览器通过结果 |
| 公共资源边界 | 完整 CI source inventory 与原有 Avatar synthetic 检查通过；未增加 PNG 白名单、二进制文件或编码图片 |
| 文档契约 | 对应提交的 Documentation contracts workflow 通过 |
| 文档引用 | 本轮 9 份 Markdown 的 101 处相对链接及 5 处锚点通过检查；执行记录 JSON 解析通过 |
| 截图复核 | 抽查 4 张：桌面棋盘格/2×、深色闭眼/停止、方形导入留白、320 CSS px 窄屏；控件与图面一致，窄屏放大画布局部滚动 |
| 图稿概念检查 | 见[栖光 v0.2 样张记录](../art-direction/qiguang-review-v0.2.md)，与工具测试分开 |

浏览器测试使用 Playwright 1.62.1 的 Chromium，通过 `file://` 直接打开页面，不启动 Core 或本地服务。图片夹具在测试运行内生成，不提交图片到源码；各场景设置断言，要求不发出 HTTP/HTTPS/WebSocket 请求。

实际 `execution.json` 中 8 个场景均为 passed，`pageErrors` 和 `externalRequests` 均为空。独立 SVG 上的旧操作确实抛出 `TypeError: Cannot set property className of #<SVGElement> which has only a getter`；修订页面完成初始化与全部交互检查。

## 3. 浏览器场景与证据输出

1. SVG 初始化、八表情、配色和键盘选择；在独立新建的 SVG 上复现旧赋值操作并记录实际异常。
2. 两档 CSS 尺度、归一化脚底与安全区、四背景。
3. 手动停止在多种改选后保持，单次演出正常结束。
4. 运行中改变系统减少动态，手动停止及可见性事件保持控制意图。
5. 三种本地图片格式解码、单图长宽比及不可用表情控件。
6. 八格裁切顺序、坏图片与不可整除布局的恢复。
7. 迟到加载、改选和清除之间的先后关系。
8. 320 CSS px 窄屏的局部滚动及 JSON 下载内容。

CI artifact `avatar-art-preview-browser` 保存环境/逐场景结果的 `execution.json`、8 张场景截图和导出的 `narrow-review.json`，保留 14 天。截图在测试 runner 的临时目录生成，不写入 git。

本次 artifact ID 为 `14915961189`，压缩包 SHA-256 为 `93ed2b003e730cbad919e82f487aabed578224ac0ba4eb571319c5e3a47e2028`；下载后摘要核对一致。原始执行 JSON 保存在上方快照中，长期复核不依赖临时截图保留期。

可见性场景通过受控的 `document.hidden` 与 `visibilitychange` 验证事件接线，未测操作系统切换窗口。系统减少动态通过浏览器媒体偏好模拟。上述结果不代替 macOS/iPhone、Live2D、完整 ART-QA 或生产资源验收。

## 4. 复现

按[预览器 README](../../spikes/avatar/art-preview/README.md)执行 Node 与 Playwright 命令。运行方式和 CI 配置分别见[工具源目录](../../spikes/avatar/art-preview/)与 [avatar-contracts workflow](https://github.com/lgw2023/U-AETHERIA/blob/9427a9eff8eb3a5f81f5747bf605e893b52f7753/.github/workflows/avatar-contracts.yml)。

