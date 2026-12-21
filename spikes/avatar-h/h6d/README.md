# 栖光 H6D · 独立 Metal 预览

[投影与预算](../../../docs/art-direction/qiguang-h/h6d.md) · [签收板与标点](../../../docs/art-direction/qiguang-h/h6d-art.md)

本目录只构建 H 线独立预览。H7 原构建步骤在仓外复现，随后只对临时副本应用补丁。H6 合成完成后，Turn.metal 在 H7 同一绘制编码器中投影，最后绘制书手。无录屏、麦克风、网络、默认发行或主应用入口。

## 本机复现

使用 Xcode、libpng、pkg-config、Node、ImageMagick 与 Python 3。所有参数用绝对路径。OUT 是新建私有目录。前六个文件与 H7B 相同。TURN 是已签扩展，TURN_PIN 是单独固定的公钥。签名在包名后追加 .sig。已有包跳过下面的离线制作步骤。

```sh
umask 077
node test.mjs
python3 -B test_gate.py
node slice.mjs "$MASTER" "$BOARD" "$BASE" "$TURN"
xcrun swiftc issue.swift -o "$OUT/issue"
"$OUT/issue" "$TRUST" "$TURN"
```

TRUST 须为本机私有安全隔区句柄目录。新建密钥产生不同公钥，无法通过现有验证。不要替换公钥或将句柄复制到预览包。原件、密钥材料、图集与证据不入库。私有输入能重新验证的前提是精确匹配已签收的版本。

```sh
bash build.sh "$OUT"
set -- "$BASE" "$ROOT" "$FACE" "$FACE_ROOT" "$BOOK" "$BOOK_ROOT" "$TURN" "$TURN_PIN"
"$OUT/H6D" "$@" --proof "$PROOF"
"$OUT/H6D" "$@" --movie "$MOVIE"
bash make-preview.sh "$OUT" "$APP" "$@"
python3 soak.py "$NORMAL" --soak "$OUT/H6D" "$@"
python3 soak.py "$BLOCKED" --pipe "$OUT/H6D" "$@"
python3 gate.py "$NORMAL" --soak
python3 gate.py "$BLOCKED" --soak
```

输出目录需不存在。两路可同时运行，分别占用右下方两个独立窗口。进程在预热、暂停和隐藏探针后保留完整 1800 秒动作段。满管道用 65536 字节填满共用 stdout / stderr，进程退出才读回。事件为本机小端 48 字节记录，退出后转 CSV。保留 H7 原判定与独立物理上屏判定，零时间戳不补值。另用 --hot 做 75 秒短测，--quiet 做 240 秒自适应伴读。--movie 输出 720×960 RGBA8，每帧推进两步，60 fps。

## 操作

双击私有 App。开场自动演示。D 回日常，移入角色窗口跟随，移出缓回。面板可锁定左右或回中，点「跟随」解除。A 自动阅读，T 翻页，Z 撤页，点击角色或 C 呼唤，R 结束回应。面板选十二表情，数字 1–9 依次为闭口、微开、A、I、U、E、O、E03、E08，0 停止。P 重播，空格暂停，S 缩放，Esc 退出。启用系统减少动态时禁用转头。私有预览的输入路径绑定构建位置。

## 驻留

十个局部材质页共用 16² 稀疏块、按采样点查表，零索引为透明。短牌与遮挡发束各有独立坐标。网格和投影控制随一次排队命令提交。中性收敛直接走原管线，连续 120 次空闲提交后允许退驻。换向不换包。复用前检查上个命令已完成、弱引用清空及 H7 上传窗口空闲。失效签名或预算不足时交互入口回到基座，自动验收入口拒绝缺件。
