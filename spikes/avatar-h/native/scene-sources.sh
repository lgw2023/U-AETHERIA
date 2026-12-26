# Sourced by native/build.sh. Compose the versioned H renderer variants at
# build time only. No external patches, theatre launcher, assets or review harness.
scene="$out/scene"
mkdir -p "$scene"
apply_variant() {
    patch -s -F 0 -o "$scene/$1.next" "$2" < "$3"
    mv "$scene/$1.next" "$scene/$1.swift"
}
apply_variant Painted h6/Painted.swift h7/Painted.patch
apply_variant StageH6 h6/StageH6.swift h7/StageH6.patch
apply_variant StageH6 "$scene/StageH6.swift" h6d/StageH6.patch
# Same face viewport as the qualified H8A head mip chain.
sed -i '' '/var size = rig.size/a\
        if output.width == 480 \&\& output.height == 576 \&\& output.mipmapLevelCount > 1 {\
            draw.setViewport(MTLViewport(originX:-120,originY:-40,width:720,height:960,znear:0,zfar:1))\
        }
' "$scene/StageH6.swift"
apply_variant Atlas h8a/Atlas.swift h7c/Atlas.patch
apply_variant Atlas "$scene/Atlas.swift" h7c/hybrid/Overlay.patch
apply_variant Atlas "$scene/Atlas.swift" h9/Atlas.patch
apply_variant Hybrid h7c/hybrid/Hybrid.swift h8b/Hybrid.patch
apply_variant Hybrid "$scene/Hybrid.swift" native/WorkBridge.patch
# Never compile Metal source from the private media directory.
sed -i '' 's/dir.appendingPathComponent("Bridge.metal")/Bundle.main.resourceURL!.appendingPathComponent("Bridge.metal")/' "$scene/Hybrid.swift"
patch -s -F 0 -d "$scene" -p0 < native/Libraries.patch
cat Stage.metal h6/Face.metal h7/Skin.metal > "$out/H6.metal"
{
    cat Stage.metal
    sed -E 's/vertex Quad welded7/inline Quad weldedPosition/;s/ \[\[(vertex_id|buffer\([012]\))\]\]//g' h7/Skin.metal
    cat h6d/Turn.metal
} > "$out/Turn.metal"
cat h8a/Body.metal h9/Work.metal > "$out/Body.metal"
cp h7c/Seat.metal h7c/hybrid/Bridge.metal "$out/"
scene_sources=(-D NATIVE_SCENES native/SceneSlot.swift native/WorkMedia.swift native/HoldMedia.swift h9/Work.swift h6/{Expressions,Lid}.swift
    h6d/{Head,Bundle}.swift h7/{Reader,Scene,Acting}.swift h7c/{Seat,Movement}.swift
    h7c/hybrid/{Anchors,Stream}.swift h8b/Journey.swift "$scene"/{StageH6,Painted,Atlas,Hybrid}.swift)
for option in "$@"; do
    if [[ $option == -DAETHERIA_H_CANDIDATE ]]; then scene_sources+=(-D COMPANION); fi
done
set -- "$@" -DAETHERIA_H_SCENES -framework VideoToolbox -framework CoreVideo -framework IOSurface
