#!/bin/bash
set -euo pipefail
build="$(cd "$(dirname "$0")" && pwd)/build.sh"

# An external launcher can supply prebuilt binaries and local art. No artwork
# paths are compiled in, and a checkout works with generated fixtures alone.
app=${PERCH_APP:-}
expressions=${PERCH_EXPRESSION_DIR:-}
if (( $# >= 2 )); then
    option=$(($# - 1))
    if [[ ${!option} == -expressionDir ]]; then
        expressions=${!#}
        set -- "${@:1:$#-2}"
    fi
fi
if [[ -n $expressions ]]; then
    expressions=$(cd "$expressions" && pwd)
fi
mode=${1:-perch}
printf '%s\n' '轻点角色展开轻语，⌘⇧E 切换全高侧刃，Esc 回到栖息。' \
    '右键 → 主动搭话 → 立即预览一条搭话。⌃⌥Space 被占用时自动尝试 ⌃⌥⇧Space。' >&2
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
app=${app:-$("$build")}
args=(-avatarImage "$image")
if [[ -n $back ]]; then args+=(-avatarBackImage "$back"); fi
if [[ -n $expanded ]]; then args+=(-expandedAvatarImage "$expanded"); fi
if [[ -n $rear ]]; then args+=(-expandedAvatarBackImage "$rear"); fi
if [[ -n $expressions ]]; then args+=(-expressionDir "$expressions"); fi
for png in "$image" "$back" "$expanded" "$rear"; do
    if [[ -n $png && ! -r $png ]]; then echo "Cannot read $png" >&2; exit 1; fi
done
exec open -n "$app" --args "${args[@]}"
