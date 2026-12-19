#!/usr/bin/env python3
"""Build an arm64 local candidate. Only explicit Developer ID credentials enable submission."""
import argparse
import json
import os
import plistlib
import re
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

from runtime import HERE, ROOT, excluded, install

VERSION = "0.7.0"
IDENTITY = os.getenv("DEVELOPER_ID_APPLICATION")
PROFILE = os.getenv("NOTARY_KEYCHAIN_PROFILE")


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


def output(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def sign(path, *options):
    args = ["--options", "runtime", "--timestamp"] if IDENTITY else []
    run("codesign", "--force", "--sign", IDENTITY or "-", *args, *options, path)


# Until a signed stage is admitted, Icon.m is the only artwork source.
ICON = "Contents/Resources/App.icns"
ART_SUFFIXES = (".avatar", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".avif",
                ".bmp", ".tiff", ".tif", ".svg", ".icns", ".ico", ".car", ".psd", ".zip",
                ".moc3", ".model3.json", ".motion3.json", ".exp3.json", ".mp4", ".mov")
ART_HEADERS = (b"icns", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a", b"\xff\xd8\xff",
               b"PK\x03\x04", b"MOC3", b"C03METAL", b"AVSTAGE2", b"AVATAR-STUDIO/")


def audit(app, icon_sha256):
    icon = app/ICON
    if not icon.is_file() or sha256(icon.read_bytes()).hexdigest() != icon_sha256:
        raise ValueError("missing or changed application icon")
    native = {}
    for path in sorted(app.rglob("*")):
        name = str(path.relative_to(app))
        if path.is_symlink() or "langcore" in name.lower() or excluded(path.name):
            raise ValueError(name)
        if path.is_dir():
            continue
        data = path.read_bytes()
        if name != ICON and (name.lower().endswith(ART_SUFFIXES) or data.startswith(ART_HEADERS)
                             or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")):
            raise ValueError("unexpected artwork or archive: "+name)
        if (path.suffix.lower() in (".pem", ".p12", ".key", ".env", ".sqlite", ".pyc")
                or any(item in data for item in (b"/Volumes/SSD1", os.fsencode(Path.home())+b"/", b"adapters/langcore/"))
                or re.search(rb'-----BEGIN (?:EC |RSA )?PRIVATE KEY-----|\bsk-[a-zA-Z0-9]{24,}\b', data)):
            raise ValueError("private content: "+name)
        if data[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
            libraries = output("otool", "-L", path).splitlines()[1:]
            for line in libraries:
                dep = line.strip().split(" (")[0]
                if ("WebKit" in dep or "JavaScriptCore" in dep or
                        not dep.startswith(("/System/Library/", "/usr/lib/", "@rpath/", "@loader_path/", "@executable_path/"))):
                    raise ValueError((name, dep))
            native[name] = libraries
    if "Contents/MacOS/Aetheria" not in native:
        raise ValueError("missing host")
    return native


def sources(runtime):
    for name in output("git", "ls-files", "aetheria_m0").splitlines():
        src = ROOT/name
        if src.suffix in {".py", ".mjs", ".sql", ".json"}:
            dest = runtime/src.relative_to(ROOT)
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, dest)
    avatar = runtime/"spikes/avatar"
    avatar.mkdir(parents=True)
    for name in ("quick_chat.py", "workshop_link.py"):
        shutil.copyfile(ROOT/"spikes/avatar"/name, avatar/name)


def build(args):
    if (PROFILE and not IDENTITY) or (IDENTITY and not IDENTITY.startswith("Developer ID Application: ")):
        raise ValueError("Developer ID Application identity required")
    if output("git", "status", "--porcelain") or output("uname", "-m") != "arm64":
        raise ValueError("build from a clean arm64 checkout")
    head = output("git", "rev-parse", "HEAD")
    out = args.output.resolve()
    if out.is_relative_to(ROOT):
        raise ValueError("output must be outside this checkout")
    out.mkdir(parents=True)
    image = out/"image"
    app = image/"U-AETHERIA.app"
    mac = app/"Contents/MacOS"
    res = app/"Contents/Resources"
    runtime = res/"Runtime"
    runtime.mkdir(parents=True)
    run("bash", HERE/"build.sh", mac, "-mmacosx-version-min=14.0")
    (mac/"Audit.metal").rename(res/"Audit.metal")
    if args.avatar_key:
        key = args.avatar_key.read_bytes()
        if len(key) != 65 or key[0] != 4:
            raise ValueError("expected uncompressed P-256 public point")
        (res/"Avatar.p256").write_bytes(key)
    icons = out/"App.iconset"
    icons.mkdir()
    run("xcrun", "clang", "-fobjc-arc", "-framework", "Cocoa", HERE/"Icon.m", "-o", out/"icon")
    run(out/"icon", icons)
    run("iconutil", "-c", "icns", icons, "-o", res/"App.icns")
    icon_sha256 = sha256((app/ICON).read_bytes()).hexdigest()
    info = dict(CFBundleIdentifier="org.uaetheria.native", CFBundleExecutable="Aetheria", CFBundleName="U-AETHERIA",
                CFBundleIconFile="App.icns", CFBundlePackageType="APPL", CFBundleShortVersionString=VERSION,
                CFBundleVersion=output("git", "rev-list", "--count", "HEAD"), LSUIElement=True,
                LSMinimumSystemVersion="14.0", NSHighResolutionCapable=True,
                NSHumanReadableCopyright="U-AETHERIA contributors",
                AetheriaPrivacyDescription="本机保存角色与会话。启用文字服务后，按确认的范围向接收方发送资料。",
                NSAppTransportSecurity={"NSAllowsArbitraryLoads": False})
    (app/"Contents/Info.plist").write_bytes(plistlib.dumps(info))
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(ROOT/name, res/name)
    # No protected APIs are requested by this target.
    privacy = dict(NSPrivacyTracking=False, NSPrivacyTrackingDomains=[],
                   NSPrivacyAccessedAPITypes=[dict(NSPrivacyAccessedAPIType="NSPrivacyAccessedAPICategoryUserDefaults",
                                                 NSPrivacyAccessedAPITypeReasons=["CA92.1"])])
    (res/"PrivacyInfo.xcprivacy").write_bytes(plistlib.dumps(privacy))
    sbom = install(runtime, args.python.resolve(), args.cache.resolve())
    sources(runtime)
    (res/"build.json").write_text(json.dumps(dict(commit=head, version=VERSION, runtime=sbom), indent=2))
    entitlements = out/"node.plist"
    entitlements.write_bytes(plistlib.dumps({"com.apple.security.cs.allow-jit": True}))
    for name in audit(app, icon_sha256):
        binary = app/name
        if binary != mac/"Aetheria":
            sign(binary, *(["--entitlements", entitlements] if binary == runtime/"node" and IDENTITY else []))
    # Exercise the relocated, isolated interpreter and all live text exports.
    subprocess.run([runtime/"python/bin/python3.12", "-B", "-E", "-S", "-c",
                    "import aetheria_m0.__main__, spikes.avatar.quick_chat, ssl, sqlite3"], cwd=runtime, check=True)
    subprocess.run([runtime/"node", "--input-type=module", "-e", """
        import { publicPackage } from "./aetheria_m0/dsh_packages.mjs"
        const cli = process.cwd()+"/node_modules/@deepseek-ai/dsh/lib/bin.js"
        for (const pkg of ["cordis","dsh-credentials-local","dsh-llm-deepseek","dsh-session-persistence-jsonl"])
            await publicPackage(cli, "@deepseek-ai/"+pkg)
    """], cwd=runtime, env={"PATH":"/usr/bin:/bin"}, check=True)
    sign(app)
    run("codesign", "--verify", "--deep", "--strict", app)
    links = audit(app, icon_sha256)
    if head != output("git", "rev-parse", "HEAD") or output("git", "status", "--porcelain"):
        raise ValueError("checkout changed")
    dmg = out/f"U-AETHERIA-{VERSION}-arm64.dmg"
    (image/"Applications").symlink_to("/Applications")
    run("hdiutil", "create", "-fs", "HFS+", "-format", "UDZO", "-volname", "U-AETHERIA", "-srcfolder", image, dmg)
    if IDENTITY:
        run("codesign", "-s", IDENTITY, "--timestamp", dmg)
    if PROFILE:
        run("xcrun", "notarytool", "submit", dmg, "--keychain-profile", PROFILE, "--wait")
        run("xcrun", "stapler", "staple", dmg)
        run("xcrun", "stapler", "validate", dmg)
    run("hdiutil", "verify", dmg)
    report = dict(commit=head, version=VERSION, signature="Developer ID" if IDENTITY else "ad-hoc",
                  notarized=bool(PROFILE), icon_sha256=icon_sha256, dmg_sha256=sha256(dmg.read_bytes()).hexdigest(), links=links)
    (out/"verification.json").write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("output", "python", "cache", "avatar-key"):
        parser.add_argument("--"+flag, type=Path, required=flag != "avatar-key")
    build(parser.parse_args())
