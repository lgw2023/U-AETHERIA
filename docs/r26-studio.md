# 栖光 C03 · R26 本机 Studio

父提交 d9499d3825a9fbc0a927349ee72a372726aeb42e。正式产品仍为 QIGUANG-C03-R09-FULL-BODY-D36。保留 R21 WebGL2、R13 转身计划、原 LOCO、R25 两个冻结范围与旧回退。R24 原生和 R23 常驻结果独立。DeepSeek P0，H01 单独美术轨道，OD-010、011、012、015 开放。

## 独立启动与复核

沿用 [R25](r25-studio.md) 和 [R21](r21-studio.md) 的私有资产环境，浏览器使用本机 Chrome。WAVE_PSD 指向历史 qiguang-c03-hand-gesture-r01.psd，MOTION_ROOT 指向 qiguang-c03-motion-library-r01/motions。正面候选还需本机 psd-tools。仅监听回环地址，不公开 Studio、原件或纹理。每组证据使用新的输出目录。

```bash
# R25 冻结配置在父提交运行
python3 -m adapters.webgl2.r25_live "${assets[@]:0:6}" "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN" --port 8928
# R26 转身美术
python3 -m adapters.webgl2.r26_live "${assets[@]:0:6}" "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN" --port 8937 --garment "$ART25"
# R26 正面动作
python3 -m adapters.webgl2.r26_live "${assets[@]:0:6}" "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN" --port 8936
python3 -m adapters.webgl2.r26_control http://127.0.0.1:8936/ "$OUT/controls"
python3 -m adapters.webgl2.r25_control http://127.0.0.1:8937/ "$OUT/turn"
python3 -m adapters.webgl2.r26_front_check "${assets[@]}" "$OUT/front"
python3 -m adapters.webgl2.r26_check "${assets[@]}" "$OUT/pair/gpu" "$R19FULL" "$ART25" gpu
python3 -m adapters.webgl2.r26_check "${assets[@]}" "$OUT/pair/0" "$R19FULL" "$ART25" 0/1
python3 scripts/local_checks.py --output-parent "$OUT/checkout"
```

CPU 可按 i/N 并行，目录名为 i。复用历史 1858 个姿态的顺序，再追加 15° 到 35° 的 81 个角度。读取各层和最终预乘画布，对照同姿态 CPU，单列 A128 跨界。正面校验独立重算三角形覆盖、UV、预乘和眼部叠层。固定时钟视频的每帧来自 WebGL 实际提交。显示档位不代表物理 Retina 验收。

## 动作约定

- 使用历史 WaveL、ListenEnter、ListenExit 的 motion3 限制型贝塞尔曲线。文件和 PSD 的 SHA-256 固定在 r26_motion.py。沿用 R25 acknowledge。ListenHold 是内部阶段，无外部推断。由 Studio 显式触发。正面仍用 R25 发尾和正面骨架，不装入转身试验。
- 角色左手在画面右侧。以 E02 画布肩 (680,890)、肘 (717,959)、腕 (755,1047) 为轴，独立袖身、掌、袖口和披肩网格。固定衣摆使用 Stage、CoatSeamL、腕下衬底和 BreathTorso。展掌使用 PalmOpenL 与 PalmShadeL。WaveL 3.06 秒，三次摆腕。倾听进入 1.42 秒，自动保持 2.40 秒，退出 1.10 秒。可提前结束，进入期间的退出请求排到进入结束，防止跳姿态。
- 租约按 ticket 和 generation 去重。未停稳、暂停和隐藏时拒绝启动。运动时钟按可见且未暂停的时间推进。转向及续播优先，停止回到中性，撤权释放。没有接入摄像头、麦克风、真实桌面、人格、记忆或聊天路由。

## 转身边界

沿用 R25 后颈和冠发试验。R16 原袖缘钉住腕部，长指绕掌面延迟回收，远衬仍在后摆、双腿和前衣之后。S05 原图 (597,798) 起的 105×138 区域登记同一胸针与吊坠，固定顶针，垂坠从小环转动。仅沿原侧面金属内缘借相邻 S05 布褶，外缘保留透明轮廓。G01 继续仅在 R25 登记蒙版露出净底布。没有追加 Gemini 工单。早段额发、发饰、领口和肩部按两源有效内区分配材质，保留签名轮廓、原眼界、后颈和端点。呆毛只调整透视横截面，保留 R16 冠部锚点及五点积分。各组冻结判断、未通过角度和实际 GPU 结果随同提交的本地验收回执保存。
