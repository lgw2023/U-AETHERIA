# Avatar Workshop 合并后 macOS 原生回归 · 2026-11-24

审查基线 `824021525c73c9b3ea38b172386da6142f409a81`。Apple Silicon `arm64`、macOS 26.5.1（25F80）、Xcode 26.6（17F113）、macOS SDK 26.5，部署目标 macOS 15.7。Python 3.12.13、Node 26.3.0、SQLite 3.54.1。使用 PR #35 合并后的原生代码和同次审计通过完整性验证的本机包。AppKit 测试探针限 `PET_INSTRUMENTATION` 构建，对应应用以 ad-hoc 签名验证。

## 执行结果

| 验证 | 结果 |
| --- | --- |
| 八种外观 | 8/8 原生透明窗加载。DeepSeek、GPT、Gemini、Claude、Kimi、Grok 为 Q 版待机帧，Qwen、GLM 为立绘。10 次受控启动含八外观、重启和无包回退，全部正常退出。 |
| 动作和表情 | 六个形象各成功执行四向行走、休闲、工作和等待确认。8 × 8 个表情选择全部通过。Qwen、GLM 动作菜单缺席，手动派发休闲也没有成功事件。 |
| 播放与生命周期 | 实机验证活动片段被表情替换、隐藏时停止、恢复显示、播放完回待机，等待确认保持静止。测试进程内投递睡眠/唤醒通知后验证取消动作、禁用再启和唤醒恢复；物理电源过渡仍待专用会话验证。 |
| 动态与交互 | App 内减少动态开关停止当前片段，菜单和执行共同阻止继续播放，保留静态表情与等待姿势。验证 AppKit `ignoresMouseEvents` 开启、恢复交互及重启后的状态。系统全局 Reduce Motion 切换与下层窗口实鼠标命中仍待独立测试。 |
| 负向及兜底 | 合成单测覆盖路径穿越、哈希、符号链接、缺失、损坏、不完整动作、无表情板和无目录。原生无包应用显示素材缺失状态，无工坊菜单，仍可正常关闭。 |
| 核心写入 | `--start-host mock` 的独立 Core 数据库中 42 张 Memory、Persona、Relationship、Emotion、感知/授权及相关表的全部行前后相同。`PetWindow.mm` 手动命令分发只进入 `WorkshopPlayer`。当前移植没有为菜单嵌入任何 Consent 写入调用。 |
| 前台预览 | 用 `run.py` 的 macOS Web 单独启动 DeepSeek 预览，`portrait_loaded=true`、`fallback_visible=true`、Cubism Core 为 `null`，`static_portrait` 断言通过。只有显式本机模型路径进入独立 Live2D 验证。 |

首次实机运行中，Claude 的常规层级窗口变为遮挡，`向下行走` 按 `canShow` 门禁拒绝，探针等待超时并回收进程。重跑使用隔离 plist 中的 `top=true`，带素材的八次、重启与无包共十次运行均退出 0。真实睡眠会中断当前活动控制会话，本机无可用于试验的无人值守电源控制。物理唤醒和辅助功能端到端操作可在隔离测试会话补测。M2.1/M2.2 已存的真实电源证据保留其原有适用范围。

## 命令与证据

原始分模型 JSONL 和本机前台预览 JSON 由探针写入私有临时目录。报告只保留软件状态、数值和结果。素材权利另见[逐件审计](avatar-workshop-asset-rights-audit-2026-11-24.md)。

```sh
python3.12 -B spikes/avatar/pet/workshop_acceptance.py --pack "$AUDITED_PACK" --output "$PRIVATE_OUTPUT"
env -u CUBISM_NATIVE_ROOT spikes/avatar/apple/build.sh macos "$BUILD_OUTPUT" pet
codesign --verify --strict "$BUILD_OUTPUT/AetheriaPet.app"
python3.12 -B spikes/avatar/public_guard.py --bundle "$BUILD_OUTPUT/AetheriaPet.app"
# 前台预览，按运行说明放置已核对的本机素材后复现。
python3.12 -B spikes/avatar/run.py --platform macos --appearance DeepSeek --frames 8 --output "$PREVIEW_JSON"
```

| 命令 | 数量及结果 |
| --- | --- |
| `PYTHONPATH=spikes/avatar python3.12 -B -m unittest discover -s spikes/avatar/tests -v` | 22，失败 0，退出 0 |
| `python3.12 -B -m unittest discover -s m0/tests -v` | 76，失败 0，退出 0 |
| `python3.12 -B -m unittest discover -s spikes/reference-core -p 'test_*.py' -v` | 11，失败 0，退出 0 |
| `python3.12 -B -m unittest discover -s spikes/dsh-runtime -v` | 13，失败 0，退出 0 |
| `python3.12 -B -m unittest discover -s spikes/perception -v` | 2，失败 0，退出 0 |
| `node --test m0/tests/test_reconciliation.mjs spikes/avatar/tests/*.test.cjs` | 9，失败 0，退出 0 |
| `clang++ -std=c++17 -Wall -Wextra -pedantic spikes/avatar/tests/window_geometry.cpp -o "$WINDOW_TEST"`、执行该二进制、`node --check spikes/avatar/web/pet.js` | 均退出 0 |
| `python3.12 -B spikes/avatar/public_guard.py` 与 `--bundle` | 库与本机模型无关包检查通过，退出 0 |
