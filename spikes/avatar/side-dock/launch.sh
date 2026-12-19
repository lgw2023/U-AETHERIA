#!/bin/bash
set -euo pipefail
build="$(cd "$(dirname "$0")" && pwd)/build.sh"

# An external launcher can supply prebuilt binaries and local art. No artwork
# paths are compiled in, and a checkout works with generated fixtures alone.
app=${PERCH_APP:-}
mode=${1:-perch}
case "$mode" in
    perch) image=${PERCH_IMAGE:-} ;;
    front) image=${PERCH_FRONT_IMAGE:-} ;;
    sandwich|badge) image= ;;
    *) echo "Usage: $0 [perch|front|sandwich|badge] [front.png [back.png]]" >&2; exit 2 ;;
esac
image=${2:-$image}
back=${3:-}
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
for png in "$image" "$back"; do
    if [[ -n $png && ! -r $png ]]; then echo "Cannot read $png" >&2; exit 1; fi
done
exec open -n "$app" --args "${args[@]}"
