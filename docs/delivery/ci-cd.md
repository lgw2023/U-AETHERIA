# 本地检查与工程交付

项目在开发者已有的机器上执行自动检查。仓库级 GitHub Actions 保持关闭，PR、推送、定时任务和发行均使用本地计算。所有开放任务和未来任务采用同一合并条件。

## 公开开发分支

GitHub 上的[分支列表](https://github.com/lgw2023/U-AETHERIA/branches/all)展示各线进度。完成一个可独立说明的改动后，检查暂存内容，提交并推送到同名开发分支。交付时提供分支链接和提交 SHA。推送不代表通过验收，合入主干仍需下文的本地检查。

本机共享 Git 钩子在提交和合并后运行，覆盖该仓库的所有关联工作树。新克隆如需启用，请确认 `origin` 的推送地址为 `https://github.com/lgw2023/U-AETHERIA.git`，安装 Python 3 和 Gitleaks（本机验证版本为 8.30.1）。在仓库根目录执行以下命令。若已有钩子或自定义钩子目录，先检查现有逻辑，避免覆盖。

```sh
(
  set -eu
  if git config --get core.hooksPath >/dev/null; then exit 1; fi
  hooks="$(git rev-parse --git-common-dir)/hooks"
  mkdir -p "$hooks"
  for file in post-commit post-merge gitleaks; do
    test ! -e "$hooks/$file" && test ! -L "$hooks/$file" || exit 1
  done
  install -m 755 "$(command -v gitleaks)" "$hooks/gitleaks"
  for file in post-commit post-merge; do
    install -m 755 scripts/publish_branch.py "$hooks/$file"
  done
)
```

钩子只推送已提交的内容。它检查待公开的路径、差异和提交消息，按扫描时的 SHA 推送，再读取远端分支核对。自动扫描有漏报和误报的可能，提交前仍需人工检查。直接在本机 `main` 产生的新提交先推到 `lgw/main-review`。分离 HEAD 用于验收，需要发布时先创建具名开发分支。

网络错误、扫描告警或历史分叉会保留本地提交。Git 提交成功也要检查推送结果。解决原因后，在对应分支运行 `git hook run post-commit` 补推。未安装钩子时，检查全部待公开提交后在开发分支执行 `git push -u origin HEAD`。用 `git rev-parse HEAD` 和 `git ls-remote --heads origin "refs/heads/$(git branch --show-current)"` 比对提交。禁止强制覆盖公开历史。

## 运行与取证

在当前 macOS 登录会话中准备 Git、Python 3.12、Node.js 22.12+（含 npm）、C++ 编译器和带 macOS SDK 的 Xcode 工具链。首次运行会下载公开开发依赖和 Playwright Chromium。将 Python 虚拟环境置于仓库外，从仓库根执行：

```sh
python3.12 -m venv "$HOME/.venvs/u-aetheria-checks"
. "$HOME/.venvs/u-aetheria-checks/bin/activate"
python -m pip install jsonschema==4.26.0
python3 scripts/local_checks.py
```

默认依次运行 `contracts`、`synthetic`、`art-preview` 和 `native-workshop`。开发中可按名称单跑，例如 `python3 scripts/local_checks.py art-preview`。前三组也可在本地 Linux 环境运行，浏览器需已安装 Chromium 的系统依赖。AppKit 组使用本机原生工具链和合成像素。涉及平台兼容性时在声称支持的目标系统补测，并明确记录环境。

每次运行打印独立证据目录，包含各组日志、原生和浏览器产物及 `summary.json`。正式记录可用 `--output-parent <仓库外目录>` 指定长期保存位置。对迁移前尚无入口的 PR，从该 PR 的干净工作树调用主线脚本的绝对路径，记录脚本版本与被测 SHA。PR 只附脱敏摘要和证据索引。完整四组退出码为零、`clean_commit` 为真、最终 head 匹配且适用专项验收及审查完成时可合并。head 改变后重新核验；冲突解决或基线变动影响行为时补验合并结果。额度刷新和历史 Actions 结论均不参与此判断。

## 1. 当前仓库实际自动检查

| 检查 | 本地执行内容 | 能证明什么 |
|---|---|---|
| OpenAPI lint | Redocly CLI 检查设计草案 | 语法/结构规则；不证明全部产品操作已有路由 |
| JSON Schema 与 Registry | 解析JSON，检查名称唯一、payload引用、生产者/消费者及指定字段 | 结构关联；不等于领域语义批准 |
| Payload fixtures | 运行 validate_protocol_contracts.py 生成最小样例并做Schema正/负向检查 | 选定结构约束；不等于跨客户端、权限或全部重放行为验证 |
| SQLite drafts | 在空内存库执行4份SQL草案并检查FK；运行归属负向样例 | 草案可执行及所列关系不变量；不等于一条生产升级链 |
| Reference Core | 执行已有实验模型的invariant tests | 该实验模型被测规则；不证明未来应用实现、平台或恢复能力 |
| M0 骨架 | 本地执行 Python 标准库的 Host/Core、SQLite 和 IPC 测试 | 骨架命令与状态不变量；[真实 DSH 回归](../../m0/README.md) 在 macOS 独立执行 |
| Spike A | 本地执行合成 Host/Core/DSH 和本地 socket 测试 | 协议与故障夹具的断言；真实 DSH/macOS 证据见 [Spike A 报告](../spikes/spike-a-results.md) |
| Avatar source / synthetic | 检查公开仓库的源码资源边界，运行 Avatar 的 Python、Node 和几何合成回归 | 当前 source/synthetic inventory 与被测规则；不验证第三方模型或授权资格 |
| 原生 WorkshopPlayer | `native-workshop` 在当前 Mac 编译普通及 instrumentation AppKit 桌宠，以内存合成图运行实际播放器并保存 JSON | 吃饭时序、动作取消/替换、表情裁切、镜像、缓存与计时器有界；不替代目标 Mac 的原始角色视觉与长时驻留验收，见[本轮报告](../quality/avatar-workshop-native-regression-2026-11-25.md) |
| 原生外观与工坊短时驻留 | 同一原生检查组验证共用 PortraitView 的几何/alpha/镜像/离屏密度，生成 41 场景审阅册，并执行 120 秒实际 AppKit 驻留及减少动态的预期拒绝 | 合成输入使用显式进程内动态夹具，记录实际/有效设置，不写系统偏好；覆盖渲染、生命周期、缓存与资源记录。原画人工结论和完整 1800 秒常驻另行记证，见[外观验收报告](../quality/avatar-appearance-review-2026-11-25.md) |
| ART-W06 栖光原生样本 | `native-workshop`调用`run_qiguang_native.py --synthetic`，编译独立窗口并使用相同WorkshopPlayer/PortraitView；素材包与协议断言单元测试由`synthetic`发现 | 43路/42合成PNG、32段真实时序、静态捕获、换源/控制/退出；Mac实际状态与原画专项见[本轮记录](../quality/qiguang-native-sample-c03-r01-2026-11-27.md)，不由代码接线推导运行通过 |
| ART-W07 外观工作室原型 | `art-preview`增加`export-studio-reference.py --check`、`studio-core.test.cjs`及`studio-browser.test.cjs`；浏览器按W06准备器显式生成合成包 | 来源引用、导入与能力、预览/确认两阶段、旧确认保留、有限播放和清理；实际运行状态见[原型报告](../quality/appearance-studio-prototype-r01-2026-11-27.md)。不证明生产Core Binding、原画目视或平台验收 |
| 独立外观预览器 | `art-preview` 组运行 Node 逻辑测试及锁定 Playwright 的 Chromium 回归，保存截图与 execution.json；完整节奏验收中 18 项逻辑、25 组本机 Chromium 均通过，见[完整节奏报告](../quality/qiguang-book-cycle-c03-r01-2026-11-26.md) | file:// 初始化、单图/八格导入、比例、控制与减少动态；分镜另覆盖完整时长、分组/局部依赖、共享来源、暂停取消、后发导入和清理。旧四组十二条保留，cycle 新增 15/14/30 段、P03 可选和整段接缝检查，本机另完成两档 6 次正常速度实播与 389 对原画网页证据。工作树/源码 VM、离线原画和 MP4 均不代替最终 clean head 四组或真实网页/平台验收；历史接受结论见[下沿报告](../quality/qiguang-book-boundary-c03-r01-2026-11-26.md)，命令见[运行说明](../../spikes/avatar/art-preview/README.md) |

R02新增`cycle-r02`三条配置与M01/M02依赖，保持旧五组十五条；20项预览Node逻辑、27组Chromium及两档六次R02原画实播已通过，最终干净head四组门禁见[PR #93](https://github.com/lgw2023/U-AETHERIA/pull/93)及[R02记录](../quality/qiguang-book-cycle-c03-r02-2026-11-26.md)。上表完整节奏R01的18/25保留为该历史版本结果。

2026-11-27 [Issue #94](https://github.com/lgw2023/U-AETHERIA/issues/94)为`art-preview`组增加只读审阅索引来源核验和8项Python专项，随后执行既有Node/Chromium检查；回执名为`avatar-art-review-index.json`。默认只比较公开仓库的登记字段，`asset_checks.status=not_run`。实际原件可通过显式`--asset-root`另行核对，命令见[预览器说明](../../spikes/avatar/art-preview/README.md#od-041-制作资料索引核验)。此工具不改变生产资源契约，自动索引通过不计美术验收。本阶段实际运行范围与最终门禁状态见[执行记录](../quality/qiguang-c03-selection-2026-11-27.md)。

**当前未自动启用：** 全库Markdown文件/锚点检查、Feature/ADR/验收ID引用检查、OpenAPI breaking-change、Swift/TypeScript兼容fixtures、完整迁移升级、完整的 Secret/依赖/许可/生产资源扫描和平台实机测试。Avatar 的 source/synthetic 边界检查只覆盖其脚本明确列出的规则。全库引用可以在文档评审中人工或以临时静态工具检查，需逐次记录结果；不因此宣称持续CI门禁已建立。

## 2. 未来应用 PR 门禁（目标）

按获批交付范围扩展本地检查：

- Markdown链接、锚点、定义入口、Feature/ADR/验收追踪。
- OpenAPI lint、breaking-change、请求/响应/错误样例与客户端兼容。
- Command/Event Schema、幂等、条件字段和跨进程恢复fixture。
- 编号migration、支持升级起点、复合归属约束、删除和恢复测试。
- 对应模块的unit、contract、integration及必要E2E。
- Secret、依赖漏洞、LICENSE/NOTICE、资源manifest/哈希/分发权检查。
- 本地 macOS/iOS 测试环境与实机矩阵，专项验收按实际执行范围附证。

检查是否已启用以本地脚本及运行记录为准。必须分别记录Planned、Blocked、Passed和Failed。

## 3. 分支与提交

建议保护main，要求PR及适用检查；具体保护规则与Reviewer配置以实际仓库设置为准。Founder保留项目方向和正式发行权，日常审查可授权Maintainer。DCO sign-off已由CONTRIBUTING要求，自动强制校验仍为[OD-038](../implementation/open-decisions.md#od-038)。

跨文档变更按[协同规范](../implementation/documentation-coordination.md)检查定义入口和上下游，不把PR合并视为Approved、Validated或Frozen。

## 4. 构建产物与秘密

未来构建产物应可追溯至commit、依赖锁文件、工具链与环境，附SBOM、许可/资源清单、兼容矩阵和签名验证。私人YUI及用户数据不得进入公开产物。

签名密钥、Apple证书、公证凭据与发布Token保存在受控Secret Store。本地 PR 检查使用合成凭据；正式发布采用受保护环境和最小权限。

## 5. 目标发布流程

PR评审与本地检查通过后进入内部构建、平台QA、候选发行评审、签名发布及发布后核对。具体证据由[发行管理](release-management.md)和[安全/隐私门禁](../operations/release-security-and-privacy-gates.md)规定。

失败时停止推广并按回滚流程处理。应用二进制回滚不意味着数据库可自动降级；迁移和恢复必须有单独证据。
