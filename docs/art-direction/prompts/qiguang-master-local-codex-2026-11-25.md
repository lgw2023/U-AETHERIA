# 栖光女性 Q 版母版 · 本地 Codex 阶段任务提示词

> 本提示词为原件取得阶段的历史任务，该阶段已完成。当前候选 C03 的接收、实际网页复核与回写请使用[本轮任务](qiguang-master-c01-local-codex-2026-11-25.md)。

**日期：2026-11-25 · 工作包：ART-W05 / ART-W02 · Issue：[#61](https://github.com/lgw2023/U-AETHERIA/issues/61)。**

以下内容可整体复制给本地 Codex。执行记录按实际结果回写，不将本任务词中的计划记为已完成。

---

## 任务目的与完成目标

你负责 U-AETHERIA 栖光女性辅助角色的正式参考入库核对、制作说明落实、本机静态审阅及交付回写。按“取得并查看正式原图 → 填实制作 brief → 制作首个女性 Q 版母版 → 静态审阅”推进本阶段。

本阶段要交付可追溯的两图参考核对、实际造型与构图要求、首个母版候选及目标尺寸审阅记录。八表情、正侧背、匹配半身、动作、分层和建模属于母版稳定后的后续切片；在本阶段结束时写清下一交付物。

PR #63 合并时的历史交接：**两张正式原图仅已核对 Release 元数据；本轮尚未取得文件字节、校验原件或实际查看画面。浏览器下载未成功，母版生成尚未启动。** 制作准备文档已有入口，视觉识别点仍待原图核验。不要把这些状态写成“参考图已审阅”或“母版已完成”。

本机续记（2026-11-25）：两张原件已下载、逐字节摘要核验并实际查看。再次使用本任务词时，从[已核验的制作 brief](../qiguang-master-production-brief.md)第 3 节接续，将两张原件同时交给 ChatGPT 生成首个候选；收到候选后再执行静态审阅。

## 1. 基线、协作与必读

本任务词核对的最新主线是 `82c5e0be16970068f0ae0f3845b10fed4aea4173`，已合入 [PR #60](https://github.com/lgw2023/U-AETHERIA/pull/60) 的 AVA-A3 快捷聊天。较早的 `cc863bfbddfc85e43fa2e75d3ee6148bc6c4423e` 是 PR #58 收尾基线，不应回退到该提交覆盖新成果。

开始时检查工作树、fetch 最新 `main`，记录本次实际起始提交。已有未提交修改时保留现场，必要时另建 worktree；不 reset 或覆盖他人工作。后续主线有更新时整合有关变化。继续使用 Issue #61；仅在出现独立后续工程阶段时创建新 Issue，并同时提供下一份本地 Codex 阶段任务词。

先读最新文件：

- `AGENTS.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md`、`SECURITY.md`。
- `docs/implementation/documentation-coordination.md`。
- `docs/art-direction/README.md`、`delivery-plan.md`、`official-character.md`、`independent-evolution.md`。
- `docs/art-direction/qiguang-master-production-brief.md`：当前为制作准备，视觉项待核验。
- `docs/art-direction/qiguang-reference-assets.json`：参考元数据及字节验收依据。
- `docs/quality/qiguang-reference-intake-2026-11-25.md`：本次取得情况与证据范围。
- `docs/art-direction/chibi-design.md`、`expression-library.md`、`asset-quality-standard.md`。
- `spikes/avatar/art-preview/README.md`、`spikes/avatar/pet/README.md`。

涉及正式资源接入时再读 Asset Pipeline、Presentation Coordinator 与 Binding 定义。本阶段以美术制作与静态审阅为范围；不改变默认 DeepSeek、Core 权威状态、自动表现策略或生产资源契约。

## 2. 第一步：取得原件、核验并实际查看

正式来源是项目负责人指定的[栖光设计参考 Release](https://github.com/lgw2023/U-AETHERIA/releases/tag/untagged-eb05dfe7a0daed5a6e71)。该 Release 当前为草稿；Release ID 为 `456743641`，其元数据中的 tag 为 `qiguang-design-references-2026-11-24`。不要为下载原图发布 Release 或修改权限。

| 文件 | Asset ID | 预期字节数 | Release 声明的 SHA-256 |
|---|---|---|---|
| `qiguang-female-companion-design-specification-01.png` | `787140676` | 2624129 | `947793a2609a30a439b9b6935b34d9eeaa3ab5ddfc37824d0061121a37310e48` |
| `qiguang-character-design-and-project-update-02.png` | `787140702` | 2810855 | `c40aa4785d455f18c8e16b4075096eac0ef7a36154385dab119e3f563687c50c` |

元数据称两张图均为 **1536 × 1024 PNG**；尺寸也必须由实际文件核验。文件名、Release 名称和文字 brief 不能代替查看原图。

### 2.1 可在本机尝试的下载命令

以下为**待执行建议，交接时没有执行成功记录**。仅当本机已有 `gh` 认证且该账户能够读取此仓库的草稿 Release 时使用。先确认所用账户与访问范围；不要输出 token、复制凭据或修改账户设置来绕过访问限制。新建仓库外私有目录保存下载，避免覆盖现有文件。

在 macOS 的 shell 中执行：

```sh
gh auth status --hostname github.com
QIGUANG_INTAKE="$(mktemp -d "${TMPDIR:-/tmp}/aetheria-qiguang-XXXXXX")"
chmod 700 "$QIGUANG_INTAKE"

gh api repos/lgw2023/U-AETHERIA/releases/assets/787140676 \
  -H 'Accept: application/octet-stream' \
  > "$QIGUANG_INTAKE/qiguang-female-companion-design-specification-01.png"

gh api repos/lgw2023/U-AETHERIA/releases/assets/787140702 \
  -H 'Accept: application/octet-stream' \
  > "$QIGUANG_INTAKE/qiguang-character-design-and-project-update-02.png"
```

检查两个下载命令的实际退出码。下载失败、返回 JSON/HTML 或拿到空文件时，不把其扩展名当作 PNG 成功证据。若本机也无法取得正式原件，明确请负责人重新附上这两张原图，并停在造型提取与制作之前；其余清单、链接、文档完整性检查仍可完成。**禁止用 v0.2 中性样张、旧提示词或文字记忆补造发型、衣装、配饰和配色。**

### 2.2 字节与 PNG 头校验

以下使用 Python 标准库，核对文件字节数、SHA-256、PNG 签名和 IHDR 尺寸：

```sh
python3 - "$QIGUANG_INTAKE" <<'PY'
from hashlib import sha256
from pathlib import Path
import struct
import sys

root = Path(sys.argv[1])
expected = (
    ("qiguang-female-companion-design-specification-01.png", 2624129,
     "947793a2609a30a439b9b6935b34d9eeaa3ab5ddfc37824d0061121a37310e48"),
    ("qiguang-character-design-and-project-update-02.png", 2810855,
     "c40aa4785d455f18c8e16b4075096eac0ef7a36154385dab119e3f563687c50c"),
)
for name, size, digest in expected:
    data = (root / name).read_bytes()
    if len(data) != size or sha256(data).hexdigest() != digest:
        raise SystemExit(f"FAIL: size or SHA-256 mismatch: {name}")
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise SystemExit(f"FAIL: not a PNG with IHDR: {name}")
    dimensions = struct.unpack(">II", data[16:24])
    if dimensions != (1536, 1024):
        raise SystemExit(f"FAIL: unexpected dimensions: {name}: {dimensions}")
    print(f"PASS bytes/header: {name}; bytes={size}; size={dimensions}; sha256={digest}")
PY
```

这段检查只证明字节和文件头符合指定原件，不证明画面已被查看。随后使用可用的图像查看工具解码并实际查看两张完整原图；必要时放大关键局部。记录实际使用的查看方式、日期和观察者。没有视觉查看能力的本地 Codex 只报告字节检查结果，将已校验原件和待核对项目交给具备视觉能力的美术负责人，不代写视觉结论。

## 3. 填实原图对照与制作 brief

两图均可实际查看后，更新 `qiguang-master-production-brief.md` 和本阶段审阅记录，区分“原图直接可见”“两图有差异”“本轮制作选择”。至少写清：

1. 女性角色身份、总体轮廓、脸型、头身关系、发型、服装、配饰和主辅色；每项指出来自哪张图的哪个部分。
2. Q 版化必须保持的核心识别点，以及可简化的次要细节。左右侧统一使用“画面左/右”；涉及角色自身侧别时同时写明，避免镜像混淆。
3. 两图之间具体差异及本轮统一方案。能根据正式参考明确处理的制作取舍由美术负责人落实；实质身份冲突再汇总给负责人确认。
4. 母版画布、占比、面部区域、脚底锚点、留白、透明背景与版本化命名。
5. 首个母版仅一名角色、一个完整全身静态姿势；无标题、标注、底板和不属于参考设定的道具。基准表情按当前表情库确定并记录。

画布与安全区沿用 Q 版规范的当前制作建议，明确是本轮制作取值，不将建议自动提升为已冻结的运行契约。源稿与审阅稿均保留完整画布，避免逐图裁紧导致比例和位置漂移。

## 4. 母版制作分工

### 本地 Codex 可直接推进

- 下载/接收原件，核验文件，建立版本与来源清单。
- 在具备视觉查看能力时协助原图对照；无该能力时保留待核验状态。
- 把已核验的 brief、两张原件和精确母版要求整理成制作交接。
- 接收生成母版后检查尺寸、alpha、摘要、命名和预览导入；执行本机静态审阅、记录与必要工具修订。

### 交给具备 imagegen 或绘图能力的美术负责人

- 必须先查看这两张正式原图，再以其作为输入制作母版。
- 使用 imagegen 时提交原图作为参考，明确保留已核验的身份识别点并要求真实透明背景；保存实际 prompt、工具/制作方式、版本与产物摘要。
- 本地 Codex 没有图像生成能力时，交付可直接使用的制作 brief 和原件交接，由美术负责人产出母版；不以 SVG、CSS、拼字或旧图冒充新的女性母版。
- 产物按候选版本保存，不覆盖原件或上一候选。先检查首个母版的角色一致性、构图和边缘，再作有目标的修订。

母版完成后才能进入以下静态审阅。如果没有取得原图或没有产出母版，准确回报阻塞项和已完成的准备工作，不标记美术交付完成。

## 5. 本机静态审阅

从仓库根目录运行：

```sh
python3 -m http.server 8080 --bind 127.0.0.1 \
  --directory spikes/avatar/art-preview
```

打开 `http://127.0.0.1:8080`，导入本轮母版，选择“单图”。页面无需构建或 npm 安装即可使用；不连接 Core 或 DSH。

依次检查并记录：

1. **186 × 248 CSS px** 的桌宠小尺寸，以及 **372 × 496 CSS px** 的放大细节。先给小尺寸判断，再解释放大观察。
2. 浅色、深色、中灰、棋盘背景；复杂背景如需补充，使用无私人内容的合成夹具。
3. 完整轮廓、脸部与饰品清晰度、发丝和衣摆边缘、白边/黑边/残底、孤立杂点。
4. 安全区和脚底参考：现工具参考线为归一化 **(0.50, 0.92)**，外廓检查区横纵为 **0.04–0.96**。参考线只用于对照，不自动修图。
5. 母版对正式原图的识别点对应情况；身体比例、左右装饰和色彩是否有未经记录的变化。

导出预览器检查 JSON，并把同版本图稿、截图入口和美术观察一起保存。JSON 表示工具设置，实际美术结论另写；单图保留自身表情，不使用 CSS 演出冒充八表情或动作资源。

浏览器 CSS px、原生逻辑点与实际纹理像素分别记录。当前 `workshop_visual_gallery.py` 与 `workshop_playback_residency.py` 使用固定 DeepSeek 输入，没有任意栖光 PNG 参数。不要把栖光塞入已审计 DeepSeek 包，也不要将 DeepSeek 图库或合成 CI 通过记为栖光原生验收。需要原生静态审阅时，另列最小适配工程阶段、Issue 与任务词，并保护已验收原素材及映射。

## 6. 修改范围、交付与记录

本阶段主要更新以下现有入口：

- `docs/art-direction/qiguang-master-production-brief.md`：原图核验、统一取值、母版要求和候选状态。
- `docs/art-direction/qiguang-reference-assets.json`：原件校验与来源记录，字段含义保持制作清单用途。
- `docs/quality/qiguang-reference-intake-2026-11-25.md`：保留本轮原始未取得状态，在后续章节记录实际取得与查看的日期及结果，不回填成此前已完成。
- `docs/art-direction/official-character.md`、`delivery-plan.md` 及外观总览：按实际进度同步，避免重复定义整套规格。
- 本轮母版制作 prompt、版本清单和独立审阅报告；下一阶段本地 Codex 提示词。

素材与含原图截图使用项目现有独立素材交付流程，仓库保存可复核的入口、文件名、版本、SHA-256、尺寸、来源、prompt 和文字结论。`spikes/avatar/public_guard.py` 检查整个已跟踪源文件清单，禁止 PNG 等未批准二进制；不要为提交图稿改写门禁或把图片编码进脚本。原图及下载目录的机器绝对路径不写进公开文档。

交付应分别说明：

| 项目 | 应提供的内容 |
|---|---|
| 原图 | 两个文件的字节/尺寸/摘要、实际查看记录、两图对照 |
| 制作 | brief 的已核验识别点与统一方案、母版要求、实际制作 prompt |
| 母版 | 候选版本、透明 PNG 入口、来源链、尺寸和 SHA-256 |
| 审阅 | 每种尺寸/背景的设置与证据、对应 ART-QA、具体通过和修订项 |
| 工程 | 必要工具变更、实际命令与结果、Issue/PR、下一阶段任务词 |

按美术质量、能力实现、平台表现、来源与发行资格四个维度分别记录。没有执行的项目写 `Planned`；发现问题写明部位、原因和复核范围。母版生成完成不等于八表情完成，工具运行成功不等于美术通过。

## 7. 验证、完成条件与既有成果保护

至少执行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
```

`public_guard.py` 使用 `git ls-files`，提交前须确保新建文本文件已纳入待检查的提交清单。检查文档内部链接、Issue 与素材入口，记录检查命令的实际退出码。纯文档/素材记录变更不新增镜像实现的测试。

若修改预览器代码，再运行对应检查：

```sh
node --test spikes/avatar/art-preview/tests/core.test.cjs
npm ci --ignore-scripts --no-audit --no-fund \
  --prefix spikes/avatar/art-preview
```

然后在 `spikes/avatar/art-preview` 目录执行：

```sh
npx playwright install chromium
npm run test:browser
```

按实际 diff 和最新工作流运行适用 CI，DCO 签署提交，PR 关联 Issue #61。满足既有检查条件且没有阻断问题时，可按持续授权合并；不直接覆盖主线。当前 Avatar CI 每个 PR 都运行；Docs CI 是否触发以实际路径和工作流为准，不将未运行任务记为通过。

本阶段在当前登录账户和现有会话完成，不要求切换系统账户、真实睡眠或反复授权。已有 DeepSeek 原画、播放器与快捷聊天成果继续保留：

- A2 原画绑定会话完整常驻 **2325.037 秒**，是已完成的原画验收。
- PR #58 合成独立播放 **123.083205 秒**，是独立短测。
- PR #60 / AVA-A3 已完成快捷聊天及 **1802.919 秒**合成常驻，依据最新本机 README 与 A3 报告；不把它记为栖光或新的原画验收。
- 当前主线的测试数可能继续变化，实际运行时记录本次结果，不套用旧基线的 75 项 Python 结果。

本轮静态母版无需强行重跑以上常驻。后续如有运行生命周期变更并确需完整常驻，按连续实测 **1800 秒**执行，记录实际起止、资源、退出码、窗口/计时器与进程清理。离屏 2× 密度、物理 2× 显示器、iPhone 分别记证。

本阶段完成条件：两张正式原件已核验并实际查看；brief 的造型项有原图依据；首个透明女性 Q 版母版候选有明确版本与入口；目标尺寸和背景审阅有具体结论；文档、Issue 和下一阶段任务词已同步。任何一项未完成时保留对应状态，并说明下一步需要的具体输入。母版未稳定前不批量扩展八表情。

## 8. 回报格式

最终按以下顺序回报：

1. **基线与范围**：起始/最终 main、分支、提交、实际修改文件。
2. **正式参考**：下载或重附来源、两个文件的字节校验、解码与实际查看是否完成。
3. **实际制作**：brief 的已核验内容、母版版本、制作方式与图稿入口；未生成时直接写明。
4. **视觉结论**：小尺寸与各背景的通过项、具体修订项、是否可作为八表情的唯一母版。
5. **验证证据**：系统/工具版本、实际命令、退出码、CI、检查 JSON 与审阅记录入口。
6. **交付状态**：Issue/PR、已完成项、仍需输入或制作的具体项目。
7. **下一阶段**：母版修订或正式八表情的输入、范围、完成标准，以及对应本地 Codex 提示词。

下一阶段八表情沿用当前表情库的自然微笑、平静、惊讶、害羞、鼓腮、闭眼轻笑、认真、委屈。复用同一母版的脸型、比例、位置、服装、配色和画布，再进行同尺寸对照；不得将重新生成的不同角色拼成一套完成品。
