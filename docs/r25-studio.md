# 栖光 C03 · R25 转身与待机

从 R21 全身候选 dc4aed80279d2ba773c8774e560d9d84bb7ea24d 分支。本地候选沿用 R21 WebGL2、R13 和 D36，生产仍为 QIGUANG-C03-R09-FULL-BODY-D36。R24 原生、R23 长测、历史标签与回退保持原状。DeepSeek P0、H01 独立轨道，OD-010、011、012、015 开放。

## 使用

沿用 [R21](r21-studio.md) 的 Python 环境、七项资产和 R19FULL。ART25 指向含已核验净底布原件的私有目录。使用本机 Chrome，服务只绑定回环地址。不要将私有目录或 Studio 公开。

```bash
python3 -m adapters.webgl2.r25_live "${assets[@]:0:6}" "$R04/assets" "$S04_REGISTRATION" "$S05_FROZEN" --port 8925 --garment "$ART25"
# 省略 --garment 及其参数即为仅启用发尾的转身 profile，待机控制相同
python3 -m adapters.webgl2.r25_control http://127.0.0.1:8925/ "$OUT/controls"
python3 -m adapters.webgl2.r25_check "${assets[@]}" "$OUT/gpu" "$R19FULL" "$ART25" gpu
python3 -m adapters.webgl2.r25_check "${assets[@]}" "$OUT/0" "$R19FULL" "$ART25" 0/1
python3 scripts/local_checks.py --output-parent "$OUT/checkout"
```

检查时用 - 代替 ART25 可单验发尾。每个输出目录须新建。CPU 可拆成 N 个 i/N 分片，与 GPU 同父目录。按 R21 历史顺序配对，末尾追加 216 个局部加密角。gpuPrior 是对 R19 原图的变化，final 是对同一美术方案 CPU 的误差。复核冻结键时使用中性滑杆或停止回稳，不能把眨眼帧当作原画。

## 独立范围

- r25-nape 在相同中心色样上应用 R21 单点相位规则。仅在两源至少一侧覆盖低于 64 时调整权重，保留原发束分界。两条路径都启用它。
- r25-study 额外用 G01、G03、S05 的侧缘曲线连接头顶和面部，范围在 y=154 以下。沿用原眼界、鼻缘深度和领口，不引入新视角。R16 原远左手按原袖口下缘锚定，掌指分区在远衬深度上做透视收窄，后摆、腿和前衣仍在其前。没有隐指新视面。
- 真正移动 G01 吊坠会露出原金边。只在金属轮廓及小范围投影下使用 Gemini 补绘的净底布，按 G01 原裁框 (478,791,204,218) 注册。原胸针以领口为轴转窄，吊坠绕小环偏移，沿用局部深度 5 和侧衣接管。S05 仍使用合并侧面。原件 QIGUANG-C03-R25-CHEST-ORNAMENT-G01-R01.jpeg，1952×2085，263210 B，SHA-256 c6da400855649071fc9dd9f092945eb6531ba8f1fc5f49784faebdfcf6f38af7。完整回件只留本机。
- 正面由同一租约接受一次 Motion 认可，1.04 秒后回到中性再续待机。基于颈轴、头部近似深度和独立呆毛顶点投影。Expression 使用 E02 注册的皮肤、巩膜、虹膜、眼睑、睫毛和发片。呼吸在腰部衰减至零。暂停和隐藏冻结动作时间，Stop 取消后停在中性，方向指令优先，重复和过时代次拒绝。检查角度属于 Scrub，回稳后才允许回应。
- 继承动作库中待机、注视和单次认可的含义。历史 Cubism 表情、口型、挥手、倾听和思考未在此适配器完整迁移。没有接入聊天、记忆、真实用户观察或情绪推断。缩小档依照画布像素评审，不代表物理显示、真实 Retina 或原生长尾准入。完整动作与局部实验的判定见同提交的本地实测回执。
