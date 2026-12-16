# W01 开发者工作台（离线只读）

U-AETHERIA W01 的独立离线只读开发者工作台，位于 `spikes/workbench/`，不依赖其他线接口、后端服务、CDN 或远端字体。直接用现代浏览器以 `file://` 打开 `index.html` 即可使用；无构建步骤、无网络请求、无数据落盘。

界面用于查看四线（A、R、H、iOS）任务状态、测试结果、CPU/内存资源趋势、运行日志与失败定位。**E / M / P / B 在展示与筛选时一律归入 A 线**（任务卡片显示为 `E→A`、`M→A`、`P→A`、`B→A`）。工作台不修改核心策略、角色判断、任务数据或其他线代码。

## 直接打开与本地加载

1. 用本地浏览器直接打开 `spikes/workbench/index.html`（`file://` 静态页面）。页面启动即显示内置合成样例。
2. 点击右上角「导入本地 JSON」，选择一个 `.json` 文件（≤ 1 MiB）。文件通过浏览器 `File.text()` 读入，仅在内存中校验与展示，不写入磁盘或浏览器存储。
3. 导入成功后，「来源」标识按数据自声明的 `meta.source` 显示为「合成样例」或「本地脱敏回执」，筛选与选中项重置到首项；刷新页面会恢复内置样例。
4. 「恢复样例」可随时回到内置合成样例。错误文件会在顶部显示友好错误列表，并保持当前数据、筛选与详情不变。

可加载的随附样例：

- `samples/redacted-receipt-sample.json`：`redacted-local` 来源标签与导入流程的格式样例，内容全部是合成替换值，**不是真实回执**。
- `tests/fixtures/injection.json`：只用于安全验收的恶意字段样例（仅以纯文本展示）。

`data/sample.js` 是 `data/sample.json` 的静态镜像，供 `file://` 直接打开时免网络加载内置样例；修改 `data/sample.json` 后运行：

```bash
node spikes/workbench/tools/embed-sample.mjs
```

单元测试会检查两者一致。

## 界面与交互

- **态势总览**：任务总数、失败/阻塞、运行/排队、测试通过率；A 线统计包含 E/M/P/B 归入项。
- **资源趋势**：CPU 使用率（`%`，固定 0–100 轴）与内存占用（`MB`）双 SVG 折线图；折线点带原生 `<title>` 提示，坐标轴与摘要带单位，并提供可展开的采样数据表。资源序列为全局快照，不按线拆分。
- **筛选**：线别（全部/A/R/H/iOS）、状态（失败/阻塞/运行中/排队中/通过）与关键词（任务 ID、标题、摘要、标签、测试名、失败原因/位置，不搜索日志正文）。
- **详情一致性**：
  - 筛选后若当前任务仍可见，保留详情、选中项与已定位日志；
  - 若当前任务被隐藏，自动回落到首个可见任务并清空定位；
  - 若筛选无结果，任务列表、详情与日志均显示空态，不保留被隐藏任务的内容；
  - 「重置筛选」清空全部条件，并尽量保留仍可见的当前详情；
  - 日志范围「当前任务」只看选中任务；「筛选范围」只看当前筛选可见任务的日志，按时间正序。
- **失败定位**：失败测试下展示 failure 卡片（失败位置、原因、关联日志 ID）。点击「定位到日志」会切换到当前任务日志范围，滚动到对应日志、高亮并聚焦，顶部显示定位条（失败测试 → 日志 ID → 日志位置）；可点「清除定位」。
- **空态**：无筛选结果、数据集无任务、任务无测试、任务无日志、无资源采样、无日志范围均有独立提示；空数据集可一键恢复内置样例。
- **键盘与窄屏**：使用原生按钮、`select`、`input`，全部可聚焦并有 `:focus-visible`；任务队列支持 Tab 与 Enter/Space 选择，线别/状态/搜索筛选保持焦点。390px 窄屏下未出现横向溢出，任务、详情、日志纵向堆叠；桌面为三栏工作区。

## 数据格式 v1.0

参考独立 Schema：`schema/workbench-v1.schema.json`（JSON Schema 2020-12 风格）。运行时由 `assets/workbench-core.js` 在本地执行等价校验，不加载任何外部校验器。

```json
{
  "schemaVersion": "1.0",
  "meta": {
    "title": "快照标题（1–80 字符）",
    "source": "synthetic | redacted-local",
    "generatedAt": "2026-12-16T06:50:00Z",
    "timezone": "Asia/Shanghai",
    "note": "来源与脱敏说明（1–240 字符）"
  },
  "tasks": [
    {
      "id": "A-E-01",
      "line": "A | R | H | iOS | E | M | P | B",
      "title": "任务标题",
      "status": "queued | running | passed | failed | blocked",
      "updatedAt": "2026-12-16T06:42:00Z",
      "summary": "任务摘要",
      "tags": ["标签"],
      "tests": [
        {
          "id": "T-AE-02",
          "name": "测试名",
          "status": "passed | failed | running | skipped",
          "durationMs": 528,
          "summary": "测试摘要"
        }
      ],
      "failures": [
        {
          "id": "F-AE-01",
          "testId": "T-AE-02",
          "logId": "L-AE-03",
          "location": "src/emotion/echo_parser.ts:142:17",
          "reason": "失败原因"
        }
      ]
    }
  ],
  "logs": [
    {
      "id": "L-AE-03",
      "taskId": "A-E-01",
      "testId": "T-AE-02",
      "at": "2026-12-16T06:41:55Z",
      "level": "error | warn | info | debug",
      "message": "日志正文",
      "location": "src/emotion/echo_parser.ts:142:17"
    }
  ],
  "resources": {
    "samples": [
      { "at": "2026-12-16T06:50:00Z", "cpuPct": 46.2, "memoryMB": 1968 }
    ]
  }
}
```

关键约束（详见 Schema 与 `assets/workbench-core.js`）：

- **严格闭合**：根节点、`meta`、任务、测试、failure、日志、资源采样均不允许未定义字段；`schemaVersion` 仅接受 `"1.0"`。
- **ID**：`[A-Za-z0-9][A-Za-z0-9._-]+`，2–40 字符；任务 ID、failure ID、日志 ID 全局唯一；同一任务内测试 ID 唯一。
- **时间**：带时区的 ISO 8601（`Z` 或 `±HH:MM`）；`meta.timezone` 需为有效 IANA 时区名（如 `Asia/Shanghai`），用于界面时间显示。
- **线别归一化**：Schema 接受 A/R/H/iOS 与兼容别名 E/M/P/B；运行时写入归一化 `line`（E/M/P/B → A）并保留 `sourceLine` 用于展示。
- **引用完整性**：failure 必须指向本任务中状态为 `failed` 的测试；引用的日志必须存在且同属当前任务，若日志 `testId` 非空还需与 failure 的测试一致；每个 `failed` 测试至少有一条 failure；日志的 `taskId`/非空 `testId` 必须存在。
- **单位与范围**：`cpuPct` 固定 `%`、`0–100`；`memoryMB` 固定 `MB`、`0–65536`；采样时间戳不可重复，运行时按时间升序排列。
- **上限**：任务 ≤ 60；每个任务测试 ≤ 30、failure ≤ 12、标签 ≤ 6；日志 ≤ 240；资源采样 ≤ 96；单文件 ≤ 1 MiB（1,048,576 字节）。字符串有明确长度上限（见 `LIMITS` 与 Schema）。
- 失败测试缺少 failure 映射会被拒绝，以保证「失败 → 测试 → 日志位置」定位链完整。

## 合成样例与脱敏边界

- 随附样例中的任务、测试、日志、路径、时间与资源数值**全部为合成内容**，不含真实账号、真实日志、真实桌面内容、真实窗口标题、凭据或用户浏览器资料。
- `meta.source` 是数据自声明字段：`synthetic` 显示「合成样例」，`redacted-local` 显示「本地脱敏回执」。工作台**不联网核验**来源，也不保证导入文件已完成真实脱敏；请勿把未脱敏的真实数据放入离线页面或随附证据。
- 导入的数据只在当前页面内存中存在；不使用 `localStorage` / `sessionStorage` / `IndexedDB` / Cookie，不下载、不上传、不写文件；刷新后回退到内置合成样例。
- 测试与截图只使用合成样例与随附合成注入夹具；未读取真实桌面、真实日志或现有浏览器配置。

## 安全设计

- **CSP**：`index.html` 通过 meta 设置 `default-src 'none'`、`script-src 'self'`、`style-src 'self'`、`connect-src 'none'`、`object-src 'none'`、`frame-src 'none'`、`base-uri 'none'`、`form-action 'none'` 等。
- **无任意 HTML**：所有动态内容使用 `document.createElement` / `createElementNS` 与 `textContent` 构建，无 `innerHTML`、`outerHTML`、`insertAdjacentHTML`、`document.write`；无内联事件处理器、无内联样式、`eval`/`new Function`/动态脚本；无 `<a>` 外部链接、无图片/iframe/object/embed 注入面。
- **无网络能力**：不调用 `fetch`、XHR、WebSocket、EventSource、sendBeacon；不引用外部字体、CSS、JS、图片或链接。CSP 的 `connect-src 'none'` 进一步阻止连接。
  - 说明：`assets/app.js` 中 `http://www.w3.org/2000/svg` 仅是 SVG 命名空间字符串，不产生请求；`schema/workbench-v1.schema.json` 中的 `$schema` 是标准方言标识，不会在运行时被加载。
- **不受控文件防护**：仅接受 `.json` 后缀且 ≤ 1 MiB 的文件，按 UTF-8 文本读取（允许 BOM）；先做文件级检查，再做 JSON 解析与严格结构校验；拒绝未知字段、重复 ID、错误引用与超限数组；错误只在页面内以纯文本列表显示，当前数据不受影响。
- **恶意字段处理**：标题、标签、测试名、位置、日志正文等一律按纯文本渲染，即使包含 `<img onerror>`、`<script>`、`<svg onload>` 也只显示字面文本；ID 经正则校验后才进入 `data-*` 属性。

## 测试与复验

全部测试可离线重复执行，使用本机 Node、全局 Playwright 与 `/Applications/Google Chrome.app`；不安装依赖、不联网。浏览器验收由 Playwright 启动 headless Chrome 并使用其自动创建的隔离临时配置（不读取现有浏览器 profile），同时将上下文设为离线。

在仓库根目录运行：

```bash
bash spikes/workbench/tests/run-acceptance.sh
```

或分开运行：

```bash
node --test spikes/workbench/tests/unit.test.mjs
NODE_PATH="$(npm root -g)" node spikes/workbench/tests/browser-acceptance.cjs
```

验收覆盖：

- **数据/静态单测（20 项）**：样例完整性与内置 JS 同步、E/M/P/B 归一化、格式版本/未知字段/原型污染形态字段、重复 ID、数组上限、时间/时区/数值、引用完整性、BOM/坏 JSON/超大文件/非 JSON 文件、筛选组合、选择回落、日志范围、失败定位解析、资源摘要与单位格式化、Schema 约束、无危险 DOM/网络/存储 API、CSP 与无内联事件/外链静态审计。
- **浏览器验收（23 项）**：`file://` + 离线启动、来源与只读标识、四线计数与别名展示、KPIs、双资源图与数据表、默认详情与日志、安全 DOM 审计、失败定位与聚焦高亮、筛选保留/回落/重置、键盘操作、搜索空态与清除、日志范围、本地导入 `redacted-local` 样例与刷新恢复、坏 JSON/错误版本/错误结构/`.html`/超大文件拒绝且保留当前状态、注入夹具纯文本展示与定位、空数据集空态与恢复样例、390px 窄屏无横向溢出与纵向布局、窄屏交互、零网络请求/零脚本错误/零 CSP 违规。

证据产物位于 `spikes/workbench/evidence/`（由该目录下的 `.gitignore` 单独忽略）：

- `unit-tests.log`、`browser-acceptance.log`：最近一次运行日志；
- `browser-report.json`：逐项检查结果、请求记录、错误与截图清单；
- `desktop-initial.png`、`desktop-failure-located.png`、`desktop-filtered.png`、`desktop-empty-filter.png`、`desktop-injection.png`：1440×1000 桌面全页截图；
- `narrow-initial.png`、`narrow-failure-located.png`：390×844 窄屏全页截图。

说明：本机沙箱不允许写入仓库外的证据目录，因此证据保存在上述被忽略的 `evidence/` 目录内，不进入版本控制。

## 限制与未验证项

- 仅在本机 macOS 的 headless Google Chrome（Playwright）实测，桌面视口 1440×1000、窄屏视口 390×844；未实测 Firefox、Safari、真实手机或触屏手势，也未做完整 WCAG/读屏人工验收。
- 文件导入验证使用 Playwright 注入文件选择事件（含隐藏 `input[type=file]` 与 `File.text()` 路径），未测试真实操作系统文件对话框的鼠标交互；不支持拖放导入。
- 工作台展示静态快照，不做实时轮询、后端同步、自动刷新、编辑、导出或持久化；资源趋势为全局快照，不支持按线拆分或缩放时间轴。
- `meta.source` 来源为数据自声明；不校验脱敏是否真实完成；不负责真实回执的生成或脱敏流程。
- 大文件/超限数据集直接拒绝而非流式处理；仅面向现代浏览器（依赖 `File.text()`、`Intl`、`TextEncoder`、CSS Grid）。
- 按要求未执行合并前全仓检查，未提交、未推送、未合并、未发布。
