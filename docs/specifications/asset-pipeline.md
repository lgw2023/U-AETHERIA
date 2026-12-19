# 角色与媒体资源流水线

> macOS Public Alpha 默认使用栖光 H01。下文涉及 DeepSeek 外观、八模型安装和返回旧默认形象的操作仅适用于历史本地版本。

**状态：Proposed；具体格式白名单和资源市场策略待验证。**

## 1. 资源类型

Character model、Outfit、Motion、Expression、Voice、Portrait、Background、CG、Sound、User-generated media。每类资源需定义 MIME/扩展名白名单、大小上限、平台兼容性、许可和内容分级。

## 2. Manifest

资源包至少描述：
- package_id、version、publisher、description
- asset_type、entrypoints、file list
- 每个文件的相对路径、size、sha256、media_type
- runtime/platform compatibility
- dependencies
- license_spdx、license_text_ref、rights_evidence
- content_rating、adult_content、minimum_age、depicts_real_person、voice_likeness_claim
- rights_evidence、moderation_status、report_contact
- distribution_targets
- attribution / NOTICE requirements

Manifest 的最终字段由 JSON Schema 固化。不能仅凭上传者声明认定资源拥有分发权。

## 3. 导入流程

Select → Preview Metadata → Validate Manifest → Validate Path/Size/Hash → Malware/Format Scan → Rights/Content Review → Stage → Load Test → Activate。

任何一步失败都不覆盖当前可用资源。解压必须阻止路径穿越、符号链接逃逸、压缩炸弹和重复文件覆盖。可执行内容默认禁止；未来如允许，必须走 Extension SDK 安全流程。

## 4. 存储与引用

数据库保存 asset_id、package_id、相对路径、哈希、许可、可见范围、大小和引用关系；大文件存资源目录。资源引用应可追踪角色、衣装、动作和历史展示。删除前检查引用；采用软禁用与孤儿资源回收策略，避免删除资源导致角色历史损坏。

## 5. 更新与回滚

资源包按不可变版本安装。更新先并行暂存，完成加载验证后切换绑定。失败恢复旧版本。角色导出可选择是否包含资源，并清楚列出外部资源引用和许可限制。

## 6. 分发渠道

macOS、iOS、TestFlight 和社区资源目录分别执行 capability/content policy。App Store 构建不能通过远程开关启用不符合渠道要求的内容。用户本地导入不等于允许再分发。

## 7. 渠道策略与成人资源

资源包安装、搜索、推荐、预览、导出和分享均需检查 distribution_targets 与当前发行渠道 capability policy。成人资源默认关闭；macOS 资格与用户设置单独检查。iOS App Store/TestFlight 不得通过隐藏开关或远程配置开放不符合渠道要求的内容。成人资源必须有适用的年龄分级、权利证明和审核状态；真人肖像/声音须有明确授权证据。用户本地导入不等于官方收录或再分发许可。详细规则见 [ADR-0027](../decisions/0027-distribution-and-content-policy.md) 与 [成人内容和同意机制](../product/adult-content-and-consent.md)。

## 8. 验收

测试路径穿越、超大文件、错误哈希、恶意压缩、缺失许可、平台不兼容、加载失败、资源更新中断、引用删除、导出/导入和渠道策略阻断。

### Spike B 私有资源包

原型保留包版本、依赖文件清单及分发目标，模型内引用也经过路径与许可范围校验。SQLite 比较当前租期和代次后提交绑定。升级、回退与禁用只修改表现缓存。OD-012 与 OD-027 决定产品导入、备份及保留规则。[M2.0 双端实测](../implementation/m20-live2d-renderer.md)

## 9. 美术制作输入

资源制作另交付[角色设定](../art-direction/character-design.md)、[画布与锚点](../art-direction/chibi-design.md)、[动作时序](../art-direction/motion-library.md)和[质量记录](../art-direction/asset-quality-standard.md)。这些制作记录为适配、预览和验收提供依据，不构成新增运行时 manifest 字段。包字段继续由本页与 OD-012 统一定义；官方原创美术与社区导入资源共用兼容及交付检查，画风要求按各自角色设定处理。

### 本机栖光静态包 R01（已实现）

PetWindow 导入时调用 C03 或十四源工作装准备器的完整原件核验，再按固定 route 取出一张 PNG。安装目录为 UI 私有资料下的 `static-packages/<package_id>/<version>/<digest>/`。`install.json` 保存格式、相对入口、字节数、包身份、样本构建提交、来源索引路径及摘要，以及原文件名核验记录。修复使用同一不可变内容身份，逐文件原子发布。展示端只读取本机安装目录。

客户端识别 `qiguang-static-png/1`、两份固定包描述和 `static-1` 映射，重读时校验入口字节、SHA-256 和完整 1086×1448 RGBA8 PNG。样本的构建提交用于追溯。十四源原生专项仍要求样本提交与测试二进制构建提交一致。[绑定契约](outfit-and-presentation-binding.md)

### 栖光工作装可选动作包 R01

「合书至空手」只供已确认的工作装显式播放一次。工作装 v1 的单 PNG 身份、W01 入口及 static-1 映射继续沿用。动作包独立登记十四原件、相位持时和精确工作装依赖。应用通过当前角色和窗口租期复核成功绑定；播放游标仅在 Renderer 内存中存活。完成、停止或中断回到成功绑定的静态图。

客户端从十四源原生样本导入，复用既有准备器验证两份来源索引、原文件名、字节数、摘要、PNG 解码、画布及导出时序，并逐字节比对私有静态包 W01。全部通过后原子替换 `motion-packages/<digest>.plist`。二进制 plist 包含原 PNG、来源核验记录和样本构建提交。运行时仅从私有安装目录读取。样本提交用于追溯，客户端兼容性取决于支持的格式、内容摘要与静态包完整身份。

动作包 `qiguang-work-close-putdown` v1 使用 `qiguang-pet-motion/1`。内容摘要取 `spec` 的 UTF-8 JSON（键排序、非 ASCII 保留、逗号和冒号无空格）的 SHA-256，覆盖格式、包 ID／版本、能力、回退、两份来源索引、完整静态包依赖和有序相位数组。每相位包括 route、原始文件名、字节数、SHA-256 与毫秒持时。支持的摘要和来源账本见[动作切片](../quality/qiguang-pet-work-motion-r01.md)。

### 本机栖光基础装取书、阅读、放书（#156）

`qiguang-base-book-cycle` v1 使用相同的私有安装格式。准备器严格核验 C03 完整样本的 43 个 route 和 42 张 PNG。安装器从 `getScript('cycle-r02-full')` 导出的序列抽取 32 个相位，保留每段持时、语义 ID、登记文件名、原件 SHA-256 和字节数。动作身份同时覆盖审阅索引摘要、时序源码与导出入口、完整静态依赖。安装时逐字节比较 P00 与私有 `qiguang-base` v1 的 `full/E02`。

两包的 `images` 数组均按相位首次引用的摘要顺序存储原 PNG。基础装 27 张原件共 29,772,081 字节，整包读取上限 30 MiB。工作装原有 14 张图、24 MiB 上限和 v1 摘要继续适用。Renderer 在后台完整准备选中包，为每个不同摘要持有一幅图，所有中性相位复用当前静态图，再按完整相位序列单次播放。身份与来源字段见[基础装清单](../quality/qiguang-pet-base-motion-r01.json)。

### 栖光基础装全身表情包（#158）

`qiguang-base-full-expressions` v1 的私有 binary plist 保存八幅独立全身原 PNG、清单和内容身份。安装器先复核完整 C03 原件样本，再按登记 route 抽取。身份覆盖格式、版本、画布、索引、八项中文名称、来源 ID、文件名、大小和摘要，以及基础装的完整静态依赖。安装前逐字节对照已装 E02，同目录临时文件验证后原子发布。单包实测 8,776,684 字节，读取上限 9 MiB。已装包按随客户端冻结的 v1 清单独立读取，制作索引和完整样本仅在导入时使用。按需读图时检查包身份与原件字节，原生端再次核摘要。[八项清单](../quality/qiguang-pet-base-expressions-r01.json)

### 栖光工作装三表情包（#181）

`qiguang-work-full-expressions` v1 与基础装共用读取器，按衣装和内容摘要选择私有安装文件。三项入口是 work/W01、work/E01、work/E07。内容身份覆盖完整工作装静态依赖、画布、独立索引摘要和按序登记的三幅原图。安装时比对 W01 原始字节，窗口呈现中性时复用静态图。三幅 PNG 共 3,103,828 字节，binary plist 为 3,105,109 字节，读取上限 4 MiB。工作装旧动作沿用两份原有索引及 v1 身份。运行包、完整样本和回执详见[阶段记录](../quality/qiguang-pet-work-expressions-r01.md)。

### 本机默认立绘

默认返回复用精选包的 `03_透明动作_深海工坊/DeepSeek/待机/01_站立待机.png`，登记 SHA-256 为 `937c94356f26de07cab3dada9dd542809c402775032f5c420d7cd8e9b4367128`。Bridge 按来源登记读取，原生窗口保留同一份已加载的原图和字节摘要。返回时核对票据摘要、解码能力和窗口中的实际图像，沿用原比例缩放及 alpha。成功返回只切换绑定，六个栖光安装包可继续使用。默认资源缺失时沿用原占位提示。

### 栖光整套资源导入 R01

本地启动器固定本次导入的 UI 资料目录、面板 owner、import_id、衣装和样本身份。基础装校验 C03 的 43 个 route／42 幅不同 PNG，抽取 E02、八个全身表情和 8360 ms 动作。工作装十四源入口抽取 W01 和 2820 ms 动作。完整工作装入口委托原十四源验证器校验子样本，再核对独立索引及两张表情图。两个入口共用子样本 W01。每次执行一次完整样本校验，后续读取按登记长度与摘要核对。表情与动作在内存中使用这次准备的中性原件核对依赖并序列化。全部通过后才进入发布。

同一启动器同时受理一项整套导入。后台按衣装共用单项安装的文件锁，锁内先检查静态，再检查依赖它的现有包。合法旧包继续沿用原文件、账本和样本构建提交。每次替换使用同目录临时文件、fsync 和逐文件 rename，组件通过现有运行时读取校验后计入完成结果。失败或取消保留已完成组件，再次导入从实际资源状态补齐。进度复用管理窗现有观察，关闭窗口按 owner 和 import_id 取消；Core 绑定、租期、表现模式与聊天由原有表现操作管理。

### macOS 外观资源详情 R01

普通桌宠对三个登记目标提供本机只读诊断。窗口请求使用现有进程内桥接与窗口代际，后台按每卡已知路径核对读取前后的文件身份。静态入口核对安装账本及 PNG，表情和动作分别核对固定规格与内嵌原件，再报告静态依赖状态。错误的可选来源字段只影响对应记录的呈现。每卡最多保留一份小报告。安装期间只读打开已有发布锁并尝试非阻塞共享锁，首次安装另核对锁文件身份。DeepSeek 的精选登记随应用打包，磁盘检查只读取本角色文件及固定索引。启动时接受的能力独立保存在运行快照中。[操作说明](../../spikes/avatar/pet/README.md#资源详情与本机检查) · [专项与边界](../quality/appearance-resource-diagnostics-r01.md)
