# 可选的栖光场景

在已验收的 Apple M4 上用独立公钥构建。输出目录和素材都放在仓外。默认构建仍使用原 H01 路径。

```sh
export AETHERIA_BUILD_H_SCENES=1
bash spikes/avatar-h/native/build.sh "$OUT" "$PIN" -DPET_INSTRUMENTATION
export AETHERIA_ENABLE_H_STAGE=1 AETHERIA_H_AVATAR="$SIGNED_BASE"
export AETHERIA_H_SCENE_ROOT="$RESOURCES"
EXPECT_SCENE=1 bash spikes/avatar-h/native/probe.sh "$OUT" "$SIGNED_BASE"
AETHERIA_H_SCENE_ROOT="$OUT/missing" EXPECT_SCENE=0 bash spikes/avatar-h/native/probe.sh "$OUT" "$SIGNED_BASE"
```

`SIGNED_BASE` 指向带同名追加 `.sig` 的 H01 文件。场景目录沿用本机验收包的只读布局，读取 `bundle/1` 至 `bundle/5`、对应签名和 `pin/1` 至 `pin/5`，以及 V01 至 V17 的 mov 和 json（V05 改用 bin）和 stool.bin。使用期间保持该目录不变。启动时校验 H01 版本、签发者、依赖链及媒体清单。附加包缺失或版本不合时保留已验证的 H01。移除场景目录环境变量再启动即可回退。H9 独立运行。

构建脚本在输出目录组合仓内 H6/C2、H6D、H7、H8A、H7C 和 H8B 的源文件与版本补丁。Metal 着色器只读构建产物。运行时无需 patch、仓外代码或剧场进程。

通过“栖光场景”菜单选择站立、坐下、阅读、翻页、撤回、休息、伸展或两个方向的步态。步态在当前舞台内播放。任务打断行走时，在下一处可停步的接触帧收步。说话沿用 AudioPose，静音与断流立即闭嘴。邀请只按本次实际绘制的表情强度回执。切换绑定清除面部、视线和记忆脉冲。

驻留表情、衣身、翻页叠层与硬解过渡共用 19.5 MiB 准入额度。完成上一条 Metal 命令后才释放衣身或解码器并换载。两张 448 × 776 桌宠表面和一次邀请回读另计，合计不得超过 24 MiB。运行时报告保守预留总量，探针另报实际计费峰值与进程物理内存峰值。
