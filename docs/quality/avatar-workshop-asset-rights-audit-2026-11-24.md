# Avatar Workshop 八模型素材授权审计 · 2026-11-24

基线 `824021525c73c9b3ea38b172386da6142f409a81`。审查范围为 Issue #36 对应的私有 Draft Release `untagged-5887282df95f6fd0dc90`。两个附件均已实际下载并验证。**公开发行白名单为空**。可保留现有附件供获准人员私有审查。后续如需准备发行包，应将项目自有文档、可替换的合成素材和逐件取得发行许可的素材分开。公开、拆包或重打包由 Founder 另行授权。

## 二进制盘点

| 附件 | 实测字节 | SHA-256 |
| --- | ---: | --- |
| `eight-model-workshop-assets-2026-11-24.zip` | 48,224,120 | `5a53e35324a8e2c42680bbffaaaf31c788cd22622e0f20bffb69e0188fb0c266` |
| `deepseek-pet-window.gif` | 600,172 | `391f37c9408c435b2a3d65f306bf98e477b5893c1c36c7044a6c832b5b87862a` |

- ZIP 中央目录含 163 个普通文件和 0 个显式目录，压缩条目合计 48,174,110 字节，解压后合计 50,400,123 字节。CRC 全部通过。最大单件压缩比 8.60 倍。路径预检覆盖重复路径、逐级 Unicode NFC 和不区分大小写冲突、绝对和穿越路径、隐藏条目、加密、符号链接、特殊文件、执行权限和常见嵌套归档及可执行文件签名。所有条目通过后才解压，逐件重新读盘计算 SHA-256。
- 150 条记录的路径唯一，各自恰好覆盖一个归档文件。150 个 SHA-256、尺寸和 alpha 声明匹配。142/142 条声明字节数匹配。8 张 JPEG 表情板缺少 `bytes`、`derived`、`frames_in_file`，审计 JSON 保留缺失并另记实际值，派生关系依据上游授权文本和查看版文件路径。153 个 PNG/JPEG 全部解码通过，含 3 张拼图。
- 150 条的上游二进制对应关系全部得到佐证。21 个完整响应直接比对 SHA-256，2 个下载连接失败或超时的文件用固定 Git 树中的 blob ID、路径及字节数复核，127 张裁切 PNG 与 6 个固定上游 WebP 中的对应矩形以解码 RGBA 逐像素比对。上游 WebP SHA-256 与固定清单一致。Grok 的 Q 版补图和动作目录中的待机图为同一内容，两个归档路径分别登记。
- 清单外 13 件包括 3 张拼图、7 件从上游复制的许可说明或源清单、3 件打包者说明或清单。7 件上游文本与所引来源字节一致。三张拼图分别继承表情、动作、立绘与 Q 版各输入的权利条件。打包者的 README、动作顺序说明、精选清单限本次私有审查。

## 逐件授权与发行结论

[逐件 JSON](avatar-workshop-asset-rights-audit-2026-11-24.json) 包含 163 件 ZIP 条目和 1 个 GIF。`rights_profile` 是一条对 `rights_profiles` 的引用，给出商业使用、修改、再分发、署名格式、相同方式共享、附加限制及渠道结论。`source_page`、`source_file`、`source_evidence` 和 `source_checks` 记录原始地址、固定提交、HTTP 和传输结果；`upstream_binary_verification` 独立记录二进制验证。渠道判定针对实际发行用途，本地读取、私有审查限 Issue 授权范围。公开源码、Release、App Store 和商业发行均需要完整权利链以及 Founder 批准。

| 范围 | 件数 | 已核实的来源及仍待核定的授权 |
| --- | ---: | --- |
| Model Muses 立绘 | 8 | 固定版本的 `LICENSE` 对文字采用 CC BY 4.0，图像按作者声明。7 件依署名、非商业二创声明登记为未标准化条款。DeepSeek 单件有 CC BY-NC-SA 4.0 声明及上善无形到 ZipZipPipe 链。作者原帖访问受阻或无法确认精确授权正文，逐件分发和品牌元素仍待确认。 |
| AI Moe Atlas 三视图 | 7 | 全数与站点源 PNG 一致。站点明确限定为生成派生展示参考且排除在下载包之外。DeepSeek 保留原角色上游声明。GLM 的原角色设计作者和许可缺失。 |
| 深海工坊动作及 Grok 补图 | 127 | 126 个动作路径和 1 个补图路径。上游 CC BY-NC-SA 4.0 只覆盖 JAdpp 所持有的适用权利。须保留原角色、图集作者、裁切及许可链。默认立绘或程序的许可范围不能补齐生成素材的底层权利。 |
| AI 娘设定图集表情 | 8 | lmy414 的补全工作声明适用 CC BY-NC-SA 4.0。JSON 分别记录原设计、生成补全与查看版来源。原角色和品牌权利仍待逐件确认。 |
| ZIP 其他文件 | 13 | 三张拼图和七件上游证据文件的公开范围待确认。三件打包说明或清单限私有审查。 |
| DeepSeek 实窗 GIF | 1 | 带有动作和表情板的派生演示，制作方的公开发行授权及各输入的权利链待确认。 |

图像对应关系与授权证据分别判定。固定作者、页面和源字节只建立出处证据。对 CC BY-NC-SA 4.0 范围内的贡献，公开分享时应保留作者及提供的版权、许可和来源链接，标明修改，采用非商业用途并以相同或兼容条款分享改编，避免附加法律或技术限制。商标权独立。对混合来源须分别核定每位权利人的许可及原角色、生成补全、拼接和记录的授权范围。[Creative Commons 法律文本](https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode) · [Atlas 三视图声明](https://selinlee.github.io/ai-moe-atlas/zh/chibi/)

| 分类 | 150 件素材记录 | 加上 13 件 ZIP 其他文件和 GIF |
| --- | ---: | ---: |
| `local_personal_use_only` | 0 | 0 |
| `private_review_only` | 0 | 3 |
| `public_noncommercial_only` | 0 | 0 |
| `public_commercial_distribution_permitted` | 0 | 0 |
| `unknown_or_blocked` | 150 | 161 |

## GIF 逐帧技术与隐私

GIF89a，186 × 248，31 帧，8,840 ms，Netscape 循环字段 0（无限循环）。25 帧为 180 ms，3 帧为 1,000 ms，其余分别为 190、300、850 ms。全局 256 色表，27 帧带 256 色局部表，首帧透明索引 0，每个合成帧同时有透明与不透明像素。扩展包含 31 个图形控制块和 1 个循环块。未见注释、纯文本扩展或尾随数据。

按时间顺序检查全部帧并以 `ffplay` 单次完整播放。第 0 帧和 26–27、30 帧为待机，1–25 帧为用钢盆吃饭，28–29 帧为静态放大表情，画面随后回到待机。动作与预期一致。透明区域内未见其他窗口或桌面，画面内未见通知、标题、路径、用户名、个人数据或调试文字。表情使用近景裁切，脸部完整可读。解码无黑帧或失败。31 帧只有 7 个逐像素不同的 RGBA 画面，7–25 帧为长时间停在同一结束姿势。该采样记录不能推断运行时是否曾丢帧。JSON 保留各帧时长、边界、RGBA 哈希及输入候选路径。

## 复现及工具

macOS 26.5.1（25F80）、Xcode 26.6（17F113）、Python 3.12.13、Python 3.13.12 / Pillow 13.0.0、GitHub CLI 2.76.2、Info-ZIP 6.00、curl 8.7.1、FFmpeg 9.1。下载、完整性检查、ZIP CRC 及解压、PNG/JPEG 和 GIF 解码、GIF 播放均退出 0。源 URL 检查 80 次，64 次完整 HTTP 200，7 次收到 HTTP 200 后传输超时，另有 9 次 HTTP 403/404/412 或 TLS 连接错误。固定树 blob 核对补齐两件大文件。HTTP 状态仅表示本次访问，权利正文须另核。

在仓库根目录运行以下命令。解压目录由验证器新建，原始文件和图像证据留在本机临时目录。

```sh
umask 077
audit_dir=$(mktemp -d)
gh auth status
gh release download untagged-5887282df95f6fd0dc90 --dir "$audit_dir" \
  --pattern eight-model-workshop-assets-2026-11-24.zip --pattern deepseek-pet-window.gif
shasum -a 256 "$audit_dir"/*.zip "$audit_dir"/*.gif
zipinfo -l "$audit_dir"/*.zip
python3.12 -B scripts/audit_avatar_workshop_archive.py "$audit_dir"/*.zip "$audit_dir"/*.gif \
  "$audit_dir/extracted" --audit docs/quality/avatar-workshop-asset-rights-audit-2026-11-24.json \
  > "$audit_dir/inventory.json"
ffprobe -v error -show_streams -show_format "$audit_dir"/*.gif
ffmpeg -v error -i "$audit_dir/deepseek-pet-window.gif" -map 0:v:0 -f null -
ffplay -loglevel error -autoexit -ignore_loop 1 -an "$audit_dir/deepseek-pet-window.gif"
```

复核上游裁切可用 `Image.open(atlas).convert('RGBA').crop(rectangle).tobytes()` 与每件 PNG 的 `convert('RGBA').tobytes()` 比对。`rectangle` 来自 JSON 中 `manifest.crop`。源文件 URL 指向固定仓库版本；对 `git_blob_evidence` 记录可通过 `gh api` 读取相应树，用 `git hash-object <extracted-file>` 比对。GIF 可用 Pillow `ImageSequence.Iterator` 按文件顺序读出各帧时长、alpha 和解码后的 RGBA 哈希。
