#!/bin/bash
set -eu
cd "$(dirname "$0")"
out=$1
src=$2/spikes/avatar/pet
mkdir -p "$out"
sed -n '/^@interface PetPanel : NSPanel/,/^@interface PetController :/ { /^@interface PetController :/!p; }' "$src/PetWindow.mm" > "$out/PetPanel.inc"
xcrun clang++ -std=c++17 -fobjc-arc -O2 -DQG_R30 -DQG_TRACE -DPET_INSTRUMENTATION -I "$out" -I "$src" \
 -framework AppKit -framework WebKit -framework CoreMedia -framework CoreVideo -framework ScreenCaptureKit \
 -framework CoreGraphics -framework QuartzCore -framework Metal -framework Carbon -lz Candidate.mm \
 "$src"/{QuickChat,ConversationWindow,HistorySearchWindow,ServiceWindow,ProfileWindow,LifecycleWindow,PersonaWindow,SocialWindow,MemoryWindow}.mm -o "$out/Companion"
codesign -f -s - --identifier org.uaetheria.r35.panel "$out/Companion"
