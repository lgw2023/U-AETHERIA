#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$1
shift
mkdir -p "$out"
metal=../../avatar-studio/adapters/metal
if [[ ${AETHERIA_BUILD_SIDE_DOCK:-0} == 1 ]]; then
    set -- "$@" -DAETHERIA_SIDE_DOCK DesktopDockBridge.mm DockNativeVoiceInputService.mm ../side-dock/{Dock,Perch}*.mm \
        -framework Carbon -framework Accelerate -framework CoreGraphics
fi
cp "$metal/Audit.metal" "$out/"
pin=$(python3 -B metallib.py "$out" Audit.metal)
xcrun clang++ -DAETHERIA_AUDIT_SHA256=\"$pin\" -std=c++20 -O2 -fobjc-arc -Wall -Werror -DNATIVE_DESKTOP "$@" \
    -framework Cocoa -framework Metal -framework QuartzCore -framework Security -framework ImageIO -framework AVFoundation -framework CoreAudio -framework Intents -framework Speech \
    "$metal/Window.mm" Desktop.mm Audio.mm VoiceProvider.mm VoiceInput.mm ../pet/{ProactiveCompanion,QuickChat,ConversationWindow,HistorySearchWindow,LifecycleWindow,MemoryWindow,PersonaWindow,ProfileWindow,ServiceWindow,SocialWindow}.mm \
    -o "$out/Aetheria"
