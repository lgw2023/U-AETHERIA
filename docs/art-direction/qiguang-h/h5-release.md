# 栖光·旗舰半身 H01 v1.0

## 冻结规格

`qiguang-h01` 沿用 H3.1 验收的 1152×1536 原生透明 RGBA8 母版，sRGB 直通道，整个画布作为视窗，底缘裁到腰线。源图的原始采样为 1086×1448。保留原分层、锚点、44 个平面、27 个运动部件和 welded-v1 标定。产品版本 v1.0 与容器 version 1、分层 revision 3 分开计。升分辨率、重拆和重校均不在本次发行范围。

Apple M4 上图层纹理与单张紧边界合成面共 15,575,040 字节（约 14.85 MiB）。宿主双缓冲和系统 drawable 单列，24 MiB 硬上限不变。中性位按全画幅逐像素核对 RGBA，连透明区也计入。验收包体 SHA-256 为 `c06bbfbdd041b3f1870350c4d00720ce5af85fd9604d5b6ad9492d56f01f552c`。

## 仅限本机私有交付

H01 保留 `private-h01-only`，C03 只作本机对照。不得随公开源码或默认 DMG 分发。签名证明字节来源，公开发行仍需独立的权利核准。发行工具仅接受上述固定包体和已核准 C03 的精确摘要，拒绝额外载荷、本机路径、密钥标记和第三方模型。H01 再经过规范清单、PNG 块白名单、逐层校验、Metal 预算与试绘。原画、工程、授权原件、验收数据库和凭据都不进交付目录。

在支持 Secure Enclave 的 Mac 上，签发工作区、信任目录和密钥目录分别建在仓外，权限 0700。设置 umask 077。首次建根使用 `issuer init ROLE PUBLIC VAULT`，H01 与 C03 各一次。VAULT 仅存本机 Secure Enclave 封装的密钥引用，权限 0600，不复制到构建机或交付目录。不可导出的私钥只在签发设备使用。先通过独立渠道核准并固化 X9.63 公钥 SHA-256，再签发。更换设备须重新建根、审查锚点、重签和重验。不得信任导入目录提供的新公钥。旧预览器的临时密钥仅供合成回归。

以下参数均为仓外绝对路径。BIN、TRUST、VAULT、OUT 和 OUT/C03 预先创建，PROJECT 指向冻结的分层工程，BASE 指向已验收的 C03 包。发行包文件禁止覆盖。审核机只需要公钥和经核准的锚点。

```sh
bash spikes/avatar-h/build-issuer.sh "$BIN"
H=c0076fa5a542d3797371096ed1f730dc36acae1696e4eece77e02beffb0aabef
C=f94ed02afeb74b3bbbc26dbfc3bf5ae75e686a4ada4b4be49e0f02f286b9507d
"$BIN/issuer" sign h01 "$TRUST/h01.pub" "$H" "$OUT/qiguang-h01.avatar" "$VAULT/h01.sealed" "$PROJECT"
"$BIN/issuer" sign c03 "$TRUST/c03.pub" "$C" "$OUT/C03/stage.avatar" "$VAULT/c03.sealed" "$BASE"
"$BIN/issuer" verify h01 "$TRUST/h01.pub" "$H" "$OUT/qiguang-h01.avatar"
"$BIN/issuer" verify c03 "$TRUST/c03.pub" "$C" "$OUT/C03/stage.avatar"
```

两条签名均为 P-256/SHA-256，DER 签名覆盖整个包，文件名追加 `.sig`。独立复核再用 HPreview 的 `--test --master` 按 [H2 离屏步骤](h2-signed-stage.md) 比较母版。

## 候选 App

在 arm64 macOS 26、Xcode、libpng 和项目锁定的 uv CPython 3.12.12 环境执行。WORK 是新的仓外构建目录，CACHE 为主线锁定的 Node 与 npm 缓存。使用干净提交，清除 Developer ID、公证和默认角色公钥环境配置。脚本先按原有 release.py 构建并验证独立的默认 DMG，再用独立的可选宿主组装本机 ad-hoc App。仅候选宿主静态链接 libpng，附带其许可证。默认构建不引用本脚本。

```sh
python3 -B spikes/avatar-h/native/package_h_candidate.py --work "$WORK" --delivery "$OUT" \
  --trust "$TRUST" --python "$(uv python find 3.12.12)" --cache "$CACHE"
```

保持 App、H01 包及其签名、C03 文件夹同级。双击后按原有安全启动流程选择离线或连接服务。候选使用独立的 H01/Core 本机资料目录。H01 由 App 内置公钥验签，C03 使用另一把公钥。小鱼菜单的「外观」提供 H01、C03、纯聊天和导入 H01，导入时选主体即可。当前会话跟踪导入来源，下次启动重新验证 App 同目录的 H01。选择纯聊天撤销待加载结果。验签失败可继续用已验证的 C03，没有可用外观时保留聊天。切换仅替换渲染器，保留同一 Host、Core 和会话。

专项构建在 native/build.sh 追加 `-DAETHERIA_H_CANDIDATE -DPET_INSTRUMENTATION`。将测试宿主放入候选副本并重新本机签名，使用独立资料目录，`H01_EXERCISE=menu` 驱动 60 次真实菜单操作。每次核对选中项、可见性、帧推进和纹理预算。交付构建不编译该入口。
