# 栖光整套样本 ZIP 直接导入 R01

在普通桌宠的「外观管理」中选中栖光衣装，点「安装或修复整套资源…」，选择相应 ZIP。未绑定或 Core 断连时也可安装。等窗口显示「资源已就绪」后，通过「应用衣装」切换。旧十四源样本只提供 W01 和动作，三表情按本机实际状态显示。[操作说明](../../spikes/avatar/pet/README.md#整套安装与修复)

| 留档文件 | ZIP 字节 | 内部入口 | SHA-256 |
| --- | ---: | --- | --- |
| `qiguang-sample-zip-r01/base-c03.zip` | 41,587,773 | `C03/sample.json` | `a5166a1037878841e33c11b7af7ffc8b62980f07ced70d29d740d3b31019820d` |
| `qiguang-pet-work-expressions-r01/work-full-sample.zip` | 16,776,709 | `sample.json` | `3eb9bc27ddee6cfeaacce7a3fbe8668d24afe730f4c7c49a29fea30587e37ade` |
| `qiguang-sample-zip-r01/legacy-work.zip` | 13,579,348 | `sample.json` | `db392747259275afc0aca7cb880eda93e9ee21a29c7eb63b3977b8c2933c674d` |

文件位于本机 `/Volumes/SSD1/u-aetheria-evidence/`。基础装的 43 个文件共 44,436,606 字节，最大单件 1,148,878 字节。工作装完整包有 18 个文件，旧包有 15 个。三种包的 manifest、原件和严格验证结果均与原目录核对。基础装保留 43 条 route 和 42 张 PNG，工作装保留共用的 W01。

导入线程在首次写入前检查成员名、类型、冲突及声明限额。中央目录上限 64 KiB。流式解码核对实际长度、CRC 和累计展开量。原验证器检查摘要、依赖和动作时序，安装锁内继续按组件发布与读回。ZIP 与 manifest 分别跟踪文件身份。安装账本保留组件来源，本次运输信息保存在当前任务回执。资源详情按所选卡显示对应任务，稳定刷新复用原检查缓存。

| 专项 | 本机证据（相对 `qiguang-sample-zip-r01/`） |
| --- | --- |
| 包身份、普通应用选择、组件结果与重开 | `inputs.json`、`ordinary/` |
| 原目录等价、复用与升级、故障、源变化、清理 | `special.jsonl`、归档单元回归 |
| 普通签名应用、受测提交、签名、最终门禁 | `delivery.json`、`signature.txt`、`gates/` |
| 尝试与复测、完整 Git 树 | `attempts.json`、`merge-proof.json` |

专项使用隔离资料和原画留档。普通应用操作与故障注入分别记录，实际截图限任务窗口。独立人工签收另计。本轮新增原画、真实外部 Provider 请求、新增完整 1800 秒常驻均为 0。最终执行记录与合并身份见 [Issue #193](https://github.com/lgw2023/U-AETHERIA/issues/193)。
