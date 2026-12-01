# 默认 DeepSeek 本机资源安装与修复 R01

普通应用从外观管理选择一次精选 ZIP。后台核验、发布并完整读回后显示磁盘就绪，用户从菜单退出整个应用，重开后从私有资料载入。菜单、默认卡及修复操作见[本机使用说明](../../spikes/avatar/pet/README.md#默认-deepseek-外观管理)。

## 安装身份

| 项目 | 登记值 |
| --- | --- |
| ZIP | `eight-model-workshop-assets-2026-11-24.zip`，48,224,120 字节，SHA-256 `5a53e35324a8e2c42680bbffaaaf31c788cd22622e0f20bffb69e0188fb0c266` |
| 归档布局 | `AI角色素材精选_八模型_2026-11-24` 下 163 个普通文件，展开共 50,400,123 字节 |
| DeepSeek 原件 | 24 件，4,381,980 字节，逐项路径、字节、SHA-256、来源与许可见[来源登记](../../spikes/avatar/deepseek_sources.json) |
| 能力依赖 | 21 件唯一图像，2,166,398 字节。附加登记包括白底立绘、三视图和未使用的动作帧 |
| 原索引 | `来源与授权/精选素材清单.json`，214,711 字节，SHA-256 `fe9d6b828c9955d1e6fbfbfd0636fc30553598397178183ecb04a3a02e99644f` |
| 私有资料 | 当前 UI 资料的 `deepseek-originals/` 下保留 25 个原相对路径，共 4,596,691 字节。另有独立的确定性记录 `install.json`，格式为 `deepseek-originals/1` |
| 运行身份 | 透明待机 PNG 的 SHA-256 为 `937c94356f26de07cab3dada9dd542809c402775032f5c420d7cd8e9b4367128`。Core 沿用既有 package、version、entry 和 digest。最近安装尝试单独写入同级 `deepseek-install-receipt.json` |

启动时选择整个私有来源。记录、索引或图像异常分别列入资源详情。未登记私有来源时采用配置的外部目录，再回落到开发环境 PACK。后台安装共用管理窗的单任务准入、所有者和取消，安装记录在完整准备后发布。磁盘检查通过共享锁识别发布，按文件身份复用缓存。

## 本机复验

本轮证据根为 `/Volumes/SSD1/u-aetheria-evidence/deepseek-private-install-r01/`。隔离资料使用当前用户会话，真实选择器及 AppKit 控件由辅助功能驱动。故障注入和正常时钟帧序另行取证。未安排独立人工签收、物理 2× 或新增 1800 秒常驻。

| 证据 | 核对内容 |
| --- | --- |
| `ordinary-final/ui.jsonl` 及同目录任务窗口图 | 缺图、未绑定及断连时选择 ZIP。关开面板保持旧快照。所选 ZIP 与旧路径不可用后，退出并重开同一应用。八表情、七组动作／等待、轻触、两套栖光及默认成功绑定恢复 |
| `fault-final/results.json` | 逐件与 ZIP 比较；健康重导的摘要、inode、mtime；坏摘要、错包、源改写及替换、并发准入、锁等待、取消、部分写失败及重试，索引／原件／记录修复和退出 |
| `clock-final/` | 外部基准与私有图源的原生实际相位、向左镜像、正常时钟结束和静态等待，吃饭播放与轻触期间的后台安装 |
| `follow-final/` | 隔离会话的自动跟随与安装回执，loopback 请求单独计数 |
| `identity-before.json`、`identity-after.json` | 普通应用签名、内置文件、输入 ZIP、外部素材目录的实际身份 |
| `gate.log`、`delivery.json`、`merge-proof.json` | 最终提交、构建来源、四组退出码、合并提交及完整树逐项比较 |
| `attempts.json` | 开发批次、失败原因、修正和对应复测位置 |

可用项目 Python 在仓库运行下列有限文件专项，输出写入新的仓库外目录。普通应用的签名、实际路径、受测提交及各批次结果随 [Issue #205](https://github.com/lgw2023/U-AETHERIA/issues/205) 的交付记录核对。

```sh
PYTHONPATH=.:spikes/avatar python3 -B spikes/avatar/pet/default_install_acceptance.py \
  --zip "/path/to/eight-model-workshop-assets-2026-11-24.zip" --output "/tmp/deepseek-install-evidence"
```
