#!/bin/bash
# W12 本线 Finder 一键入口（前台、可关停、默认不运行任务、无安装/无持久化/无系统/账户配置改动）：
# 仅当仓库位于真实 /Volumes/SSD1 卷内时，安全校验并在仓库外按需创建专用真实目录
# /Volumes/SSD1/U-Aetheria-W12-Evidence（0700，拒绝符号链接/仓库内/其他位置）；
# 随后启动本机 127.0.0.1 回环 W12 前台服务并用默认浏览器打开本次地址。
# 自动测试请传 --dry-run（不监听端口、不创建目录、不打开浏览器、不执行任务）。
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
NODE_BIN=""
for candidate in "$(command -v node 2>/dev/null || true)" /opt/homebrew/bin/node /usr/local/bin/node /usr/bin/node; do
  if [ -n "$candidate" ] && [ -x "$candidate" ]; then
    NODE_BIN="$candidate"
    break
  fi
done
if [ -z "$NODE_BIN" ]; then
  echo "W12 启动失败：未找到本机 Node 运行时（不安装依赖、不修改系统或账户配置）" >&2
  exit 1
fi
exec "$NODE_BIN" "$DIR/tools/w12-center.mjs" --auto-ssd1-parent --open "$@"
