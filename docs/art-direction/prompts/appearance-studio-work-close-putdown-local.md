# R03 本机任务

在当前 Mac 登录会话和独立工作树中运行。下方三个变量分别指向 #146 已登记原件的目录、SSD 仓库外的新样本目录和短临时目录。基础装与四源工作装使用各自准备器和已验收原件。

```sh
export TMPDIR="$STUDIO_SHORT_TMP"
python3 -B spikes/avatar/art-preview/export-studio-reference.py
python3 -B spikes/avatar/art-preview/export-studio-reference.py --check
python3 -B spikes/avatar/pet/qiguang_joined_work_sample.py prepare \
  --asset-root "$STUDIO_JOINED_ORIGINALS" --output "$STUDIO_JOINED_SAMPLE"
python3 -B spikes/avatar/pet/qiguang_joined_work_sample.py verify "$STUDIO_JOINED_SAMPLE/sample.json"
```

1. 逐字节比较样本 images 与 #148 留档，在工作室实际导入三个目录。按各自清单验证当前舞台的 Blob 图源。下载 JSON 并核对两份索引路径与摘要。
2. 在大档浅底逐一选择十四姿势，保存舞台 PNG 和页面下载的 JSON。在其余三个条件各采一对 W01。记录 CSS 尺寸、DPR、视口缩放和 PNG 实际像素。
3. 两档浅深底分别实播完整动作，保存录像、可信输入、实际赋图、同一单调时钟的相位与完成时间。检查 WP03 一次、1200 ms 接 WP06、W01 消费至 2820 ms。完成态重播、旧合书、基础完整轮各单列一次。
4. 在大档浅底完成新样本与另外两种样本的双向往返。以已采基准核对切入和返回全幅像素。分别统计复用、实际点击和新截图。
5. 手选与播放中申请应用，检查冻结的 W01 和两阶段确认。检查首帧前确认、错来源、错 profile、错代次、错 route、取消、失败、切换和导入后迟到。确认旧包后替换同 profile，检查旧图源最后一个引用释放。
6. 导入缺图、坏图、索引或时序错误包，检查旧申请取消、画面冻结和旧确认保留。检查 Stop、手选、减少动态、隐藏恢复和旧调度失效。清空、重载、重新导入后关页各自测量资源。保存宽屏及 390 px 的键盘与焦点记录。
7. 在最终干净 DCO head 重建样本、复做专项并运行完整的 `python3 scripts/local_checks.py`。保存四组日志与摘要散列。核对 PR head，合并后逐文件比对 tree，再以 Completed 关闭 #150。

SSD 仓库外证据目录名为 `studio-work-r03`，运行入口在 `runner/`，最终回执索引见 [PR #151](https://github.com/lgw2023/U-AETHERIA/pull/151)。
