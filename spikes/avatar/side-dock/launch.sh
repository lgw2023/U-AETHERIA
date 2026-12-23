#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
build="$here/build.sh"
if [[ -z ${PERCH_ART_DIR:-} && $here == /Volumes/*/* ]]; then
    volume=${here#/Volumes/}
    PERCH_ART_DIR="/Volumes/${volume%%/*}/下载"
fi

# An external launcher can supply prebuilt binaries and local art. No artwork
# paths are compiled in, and a checkout works with generated fixtures alone.
app=${PERCH_APP:-}
if [[ -z $app && -x "$here/AetheriaSideDock.app/Contents/MacOS/AetheriaSideDock" ]]; then
    app="$here/AetheriaSideDock.app"
fi
expressions=${PERCH_EXPRESSION_DIR:-}
if (( $# >= 2 )); then
    option=$(($# - 1))
    if [[ ${!option} == -expressionDir ]]; then
        expressions=${!#}
        set -- "${@:1:$#-2}"
    fi
fi
mode=${1:-perch}
printf '%s\n' '轻点角色展开轻语，⌘⇧E 切换全高侧刃，Esc 回到栖息。' \
    '面板内 ⌘1 对话，⌘2 星匣，⌘F 搜索，⌘N 新建会话，⌘. 停止回复，⌥M 静音或恢复。' \
    '输入 / 选择指令，试试 /记忆 → 星象、/白噪 或 /语音。⌥V 模拟口述，悬停回复可钉便签。' \
    '右键 → 主动搭话 → 立即预览一条搭话。⌃⌥Space 被占用时自动尝试 ⌃⌥⇧Space。' >&2
if /usr/bin/pgrep -x -u "$UID" AetheriaSideDock >/dev/null; then
    echo '检测到正在运行的实例。切换版本前请先从旧版右键菜单退出，未发送的草稿会随退出清空。' >&2
fi
echo '拖入文件、网页链接或选中文字，看到「递给栖光」后松手。每次最多 3 件，可直接回车发送。' >&2
expanded=
rear=
case "$mode" in
    perch)
        image=${PERCH_IMAGE:-}
        if [[ -z $image && $# -lt 2 ]]; then
            art=${PERCH_ART_DIR:-$HOME/Downloads}
            if [[ -r $art/qiguang-perch-peek.png && -r $art/qiguang-dock-rest.png ]]; then
                image="$art/qiguang-perch-peek.png"
                expanded="$art/qiguang-dock-rest.png"
            fi
        fi
        expanded=${PERCH_EXPANDED_IMAGE:-$expanded}
        rear=${PERCH_EXPANDED_BACK_IMAGE:-}
        ;;
    front) image=${PERCH_FRONT_IMAGE:-} ;;
    sandwich|badge) image= ;;
    *) echo "Usage: $0 [perch|front|sandwich|badge] [front.png [back.png [expanded.png [expanded-back.png]]]] [-expressionDir dir]" >&2; exit 2 ;;
esac
image=${2:-$image}
back=${3:-}
expanded=${4:-$expanded}
rear=${5:-$rear}
if [[ $mode == badge ]]; then
    app=${app:-$("$build")}
    exec open -n "$app"
elif [[ -z $image ]]; then
    if [[ -z $app || ! -r $(dirname "$app")/front.png ]]; then
        app=$("$build" --preview)
    fi
    image="$(dirname "$app")/front.png"
    if [[ $mode != front ]]; then back="$(dirname "$app")/back.png"; fi
fi
# Explicit paths win. Missing directories and unrelated PNGs are quiet.
if [[ -n $expressions ]]; then
    candidates=("$expressions")
else
    candidates=("$(dirname "$image")/expressions" "$here/expressions")
fi
expressions=
for dir in "${candidates[@]}"; do
    [[ -d $dir ]] || continue
    for file in "$dir"/{perch,rest}-{neutral,listening,thinking,happy,curious,blink}.png; do
        if [[ -f $file && -r $file ]]; then
            expressions=$(cd "$dir" && pwd)
            break 2
        fi
    done
done
app=${app:-$("$build")}
args=(-avatarImage "$image")
if [[ -n $back ]]; then args+=(-avatarBackImage "$back"); fi
if [[ -n $expanded ]]; then args+=(-expandedAvatarImage "$expanded"); fi
if [[ -n $rear ]]; then args+=(-expandedAvatarBackImage "$rear"); fi
if [[ -n $expressions ]]; then
    args+=(-expressionDir "$expressions")
    count=0
    for slot in "$expressions"/{perch-{curious,happy,blink},rest-{listening,thinking,happy,blink}}.png; do
        if [[ -r $slot ]]; then count=$((count+1)); fi
    done
    if [[ -n $expanded ]]; then echo "已发现双姿态基图，配套表情 $count/7。右键「外观」可切换情绪氛围光影。" >&2; fi
fi
for png in "$image" "$back" "$expanded" "$rear"; do
    if [[ -n $png && ! -r $png ]]; then echo "Cannot read $png" >&2; exit 1; fi
done
exec open -n "$app" --args "${args[@]}"
