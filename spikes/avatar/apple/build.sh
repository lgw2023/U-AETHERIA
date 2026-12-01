#!/bin/sh
set -eu
platform=${1:?macos or ios}
out=${2:?output directory outside the repository}
instrumentation=${4:-}
here=$(cd "$(dirname "$0")" && pwd)
case "$platform" in
  macos) sdk=macosx; triple="$(uname -m)-apple-macos15.7"; gui=AppKit; platform_name=MacOSX;;
  ios) sdk=iphonesimulator; triple="$(uname -m)-apple-ios26.2-simulator"; gui=UIKit; platform_name=iPhoneSimulator;;
  *) exit 2;;
esac
case "${3:-spike}" in
  spike) name=AvatarSpike; bundle=org.uaetheria.spikeb.renderer;;
  pet) test "$platform" = macos; name=AetheriaPet; bundle=org.uaetheria.petwindow;;
  *) exit 2;;
esac
app="$out/$name.app"
if [ "$platform" = macos ]; then exe="$app/Contents/MacOS"; meta="$app/Contents"; else exe="$app"; meta="$app"; fi
mkdir -p "$exe"
set --
if [ -n "${CUBISM_NATIVE_ROOT:-}" ]; then
  if [ "$platform" = macos ]; then lib="macos/$(uname -m)"; else lib="ios/Release-iphonesimulator-$(uname -m)"; fi
  case "$lib" in
    macos/arm64) digest=318da4dcfb4ced7221f7ec1487541152dee8c5275059b74156768d66499f0238;;
    macos/x86_64) digest=288c0cb9ff03242c5ef043f601fa4dbbb6a238ebb8c45c7132bad7d51adb7dfd;;
    ios/Release-iphonesimulator-arm64) digest=315c224a1fb2d968822549070698e19081919f548f9120c279363735321f4632;;
    ios/Release-iphonesimulator-x86_64) digest=753b45fe91637f7593d762d635411b7894a696a1901c4489776e1460945c0bed;;
    *) exit 2;;
  esac
  (cd "$CUBISM_NATIVE_ROOT/Core" &&
    echo "$digest  lib/$lib/libLive2DCubismCore.a" | shasum -a 256 --check --status &&
    echo '6f1802780d1eb36ff39705e0764f9eeed9b41c313a13ac155270c6f4ad51d53f  include/Live2DCubismCore.h' | shasum -a 256 --check --status)
  set -- -DSPIKE_NATIVE -I"$CUBISM_NATIVE_ROOT/Core/include" "$CUBISM_NATIVE_ROOT/Core/lib/$lib/libLive2DCubismCore.a"
fi
if [ "$instrumentation" = instrumentation ]; then set -- "$@" -DPET_INSTRUMENTATION; fi
if [ "$platform" = macos ]; then set -- "$@" "$here/../pet/PetWindow.mm" "$here/../pet/PetSettingsWindow.mm" "$here/../pet/PetTouch.mm" "$here/../pet/ProactiveCompanion.mm" "$here/../pet/PetOutfits.mm" "$here/../pet/NaturalIdleClock.mm" "$here/../pet/AppearanceWindow.mm" "$here/../pet/AppearancePreview.mm" "$here/../pet/OutfitImages.mm" "$here/../pet/PortraitView.mm" "$here/../pet/WorkshopPlayer.mm" "$here/../pet/WorkshopFollower.mm" "$here/../pet/QuickChat.mm" "$here/../pet/ConversationWindow.mm" "$here/../pet/HistorySearchWindow.mm" "$here/../pet/ServiceWindow.mm" "$here/../pet/ProfileWindow.mm" "$here/../pet/LifecycleWindow.mm" "$here/../pet/PersonaWindow.mm" "$here/../pet/SocialWindow.mm" "$here/../pet/MemoryWindow.mm" -framework ImageIO -framework CoreGraphics -framework Carbon; fi
xcrun --sdk "$sdk" clang++ -arch "$(uname -m)" -target "$triple" -isysroot "$(xcrun --sdk "$sdk" --show-sdk-path)" \
  -fobjc-arc -std=c++17 -O2 -Wno-deprecated-declarations \
  -framework "$gui" -framework Foundation -framework Metal -framework MetalKit -framework QuartzCore \
  "$@" -framework WebKit "$here/Main.mm" "$here/MetalAvatar.mm" -o "$exe/$name"
python3 - "$meta/Info.plist" "$platform_name" "$name" "$bundle" "$here" <<'PY'
import plistlib,subprocess,sys
info=dict(CFBundleExecutable=sys.argv[3],CFBundleIdentifier=sys.argv[4],
          CFBundleName=sys.argv[3],CFBundleVersion="1",CFBundleShortVersionString="0.1",
          CFBundlePackageType="APPL",CFBundleSupportedPlatforms=[sys.argv[2]],
          NSAppTransportSecurity=dict(NSAllowsLocalNetworking=True))
if sys.argv[3] == "AetheriaPet":
    revision = subprocess.run(["git", "-C", sys.argv[5], "rev-parse", "--verify", "HEAD"], capture_output=True, text=True)
    if revision.returncode == 0:
        info["AetheriaSourceCommit"] = revision.stdout.strip()
if sys.argv[2]=="iPhoneSimulator": info.update(UIDeviceFamily=[1,2],MinimumOSVersion="26.2",UILaunchScreen={})
with open(sys.argv[1],"wb") as f: plistlib.dump(info,f)
PY
codesign --force --sign - "$app"
