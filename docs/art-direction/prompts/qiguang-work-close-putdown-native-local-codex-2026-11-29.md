# 工作装合书至空手原生样本 R01 本机任务

在当前登录的 Mac 账户、可见窗口及最终干净 DCO 工作树执行。接续 #146 的 intake.json，将其十四张登记原件所在目录传给 ASSETS。OUT 指向 SSD 仓库外的新目录。先确认 Pillow 完整解码可用、Xcode 命令行工具、Node、磁盘可写，以及当前系统减少动态的真实值。

```sh
python3 -B spikes/avatar/pet/qiguang_joined_work_sample.py prepare --asset-root "$ASSETS" --output "$OUT/bundle"
python3 -B spikes/avatar/pet/qiguang_joined_work_sample.py verify "$OUT/bundle/sample.json"
sh spikes/avatar/pet/build_qiguang_work_sample.sh "$OUT/build" work-close-putdown
python3 -B spikes/avatar/tests/run_qiguang_work_native.py --joined --sample "$OUT/bundle/sample.json" --binary "$OUT/build/qiguang-work-close-putdown-sample" --output "$OUT/original"
python3 -B spikes/avatar/tests/run_qiguang_work_native.py --joined --synthetic --output "$OUT/synthetic"
```

1. 按两份来源索引核对十四件的名称、字节数、SHA-256、IHDR、全幅解码及复制后字节。核对构建输入摘要、时序导出名、manifest、样本与二进制提交及干净状态。更换提交后重新准备并编译。
2. 核对普通入口 W01。十四姿势各做一次 snapshot。对每份 state 核对四张图的绑定与尺寸，逐张看浅深背景、1×/2× 的头脚、书脊、手势和下沿。记录窗口及视图 pt、实际 backing scale 和可见状态。
3. 正常时钟从静止和完成态各 Play 一轮，审查实际赋图 route、来源与单调时钟。WP03 一次、连续接 WP06，W01 驻留耗尽才完成。记录每段实测持时、完成和计时器。另观察自有窗口连续画面，记录观察者及方式。
4. 在合书、WP03、下降及 W01 驻留分别 Stop，按同条件静态 W01 比对全幅像素。检查手选、活动减少动态、隐藏恢复和旧轮截止后的状态。分别记录静态及活动失败 reload、活动及减少动态成功 reload、缺件和来源不匹配。活动 snapshot 及 Pause/Resume 应明确拒绝。对 quit、EOF、程序触发原生关窗各留一份清理及进程退出回执。
5. 用旧原件重建并 verify 基础装和四源工作装，执行工作室参考表导出器的 --check。最终 head 重新执行原件专项及 python3 scripts/local_checks.py，保存四组日志、起止 head/tree、平台与摘要。核对远端 head，处理 main 并行更新，核对合并树后关闭 Issue。公开记录见[本机质量报告](../../quality/qiguang-work-close-putdown-native-r01-2026-11-29.md)及 [PR #149](https://github.com/lgw2023/U-AETHERIA/pull/149)。
