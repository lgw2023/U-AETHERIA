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

if __package__:
    from .metallib import compile_library
    from .runtime import HERE, ROOT, excluded, install
else:
    from metallib import compile_library
    from runtime import HERE, ROOT, excluded, install

VERSION = "0.9.0"
IDENTITY = os.getenv("DEVELOPER_ID_APPLICATION")
PROFILE = os.getenv("NOTARY_KEYCHAIN_PROFILE")


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


def output(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def sign(path, *options):
    args = ["--options", "runtime", "--timestamp"] if IDENTITY else []
    run("codesign", "--force", "--sign", IDENTITY or "-", *args, *options, path)


# The standalone build generates its only bundled artwork from Icon.m.
ICON = "Contents/Resources/App.icns"
IDLE = "Contents/Helpers/IdleState"
ART_SUFFIXES = (".avatar", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".avif",
                ".bmp", ".tiff", ".tif", ".svg", ".icns", ".ico", ".car", ".psd", ".zip",
                ".moc3", ".model3.json", ".motion3.json", ".exp3.json", ".mp4", ".mov", ".bin")
ART_HEADERS = (b"icns", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a", b"\xff\xd8\xff",
               b"PK\x03\x04", b"PK\x05\x06", b"HSTAGE1", b"MOC3", b"C03METAL", b"AVSTAGE2", b"AVATAR-STUDIO/")


def shaders(appearance=None):
    """Reconstruct the complete permitted Metal inputs from this checkout."""
    result = {"Audit.metal": (ROOT/"spikes/avatar-studio/adapters/metal/Audit.metal").read_bytes()}
    if appearance not in ("qiguang-h01", "qiguang-companion"):
        return result
    source = ROOT/"spikes/avatar-h"
    stage = result["Stage.metal"] = (source/"Stage.metal").read_bytes()
    if appearance == "qiguang-companion":
        skin = (source/"h7/Skin.metal").read_bytes()
        welded = skin.replace(b"vertex Quad welded7", b"inline Quad weldedPosition")
        for attribute in (b"vertex_id", b"buffer(0)", b"buffer(1)", b"buffer(2)"):
            welded = welded.replace(b" [["+attribute+b"]]", b"")
        result.update({
            "H6.metal": stage + (source/"h6/Face.metal").read_bytes() + skin,
            "Turn.metal": stage + welded + (source/"h6d/Turn.metal").read_bytes(),
            "Body.metal": (source/"h8a/Body.metal").read_bytes() + (source/"h9/Work.metal").read_bytes(),
            "Seat.metal": (source/"h7c/Seat.metal").read_bytes(),
            "Bridge.metal": (source/"h7c/hybrid/Bridge.metal").read_bytes(),
        })
    return result


def library_hashes(appearance=None):
    return {name+"lib": sha256(compile_library(name, data)).hexdigest()
            for name, data in sorted(shaders(appearance).items())}


def audit(app, icon_sha256=None):
    # H01 copies the signed default app and preserves its build manifest.
    resources = app/"Contents/Resources"
    record = resources/"build.json"
    manifest = json.loads(record.read_bytes()) if record.is_file() and not record.is_symlink() else {}
    if icon_sha256 is None:
        icon_sha256 = manifest["icon_sha256"]
    expected = shaders(manifest.get("appearance"))
    pins = library_hashes(manifest.get("appearance"))
    if manifest.get("metallib_sha256") != pins:
        raise ValueError("incorrect Metal library inventory")
    icon = app/ICON
    if icon.is_symlink() or not icon.is_file() or sha256(icon.read_bytes()).hexdigest() != icon_sha256:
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
        if path.suffix.lower() == ".metallib" or data.startswith(b"MTLB"):
            if path.parent != resources or pins.pop(path.name, None) != sha256(data).hexdigest():
                raise ValueError("unexpected Metal library: "+name)
        if path.suffix.lower() == ".metal":
            if path.parent != resources or expected.pop(path.name, None) != data:
                raise ValueError("unexpected shader: "+name)
        if (path.suffix.lower() in (".pem", ".p12", ".p8", ".key", ".env", ".sqlite", ".pyc")
                or any(item in data for item in (b"/Volumes/SSD1", os.fsencode(Path.home())+b"/", b"adapters/langcore/"))
                or re.search(rb'-----BEGIN (?:EC |RSA |ENCRYPTED |OPENSSH )?PRIVATE KEY-----|(?<![a-zA-Z0-9])sk-[a-zA-Z0-9_-]{16,}', data)):
            raise ValueError("private content: "+name)
        if data[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
            libraries = output("otool", "-L", path).splitlines()[1:]
            for line in libraries:
                dep = line.strip().split(" (")[0]
                if ("WebKit" in dep or "JavaScriptCore" in dep or
                        not dep.startswith(("/System/Library/", "/usr/lib/", "@rpath/", "@loader_path/", "@executable_path/"))):
                    raise ValueError((name, dep))
            native[name] = libraries
    if expected or pins:
        raise ValueError("missing shaders: "+", ".join(sorted([*expected, *pins])))
    if "Contents/MacOS/Aetheria" not in native:
        raise ValueError("missing host")
    if IDLE not in native or not os.access(app/IDLE, os.X_OK):
        raise ValueError("missing idle helper")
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
    for name in ("quick_chat.py", "workshop_link.py", "profile_backup.py"):
        shutil.copyfile(ROOT/"spikes/avatar"/name, avatar/name)
    sandbox = avatar/"tool_sandbox"
    sandbox.mkdir(parents=True)
    for src in sorted((ROOT/"spikes/avatar/tool_sandbox").glob("*.py")):
        shutil.copyfile(src, sandbox/src.name)


# Retire the R-P7 acceptance point even if it is accidentally pinned in a release job.
ACCEPTANCE_SHA256 = "cd4b208eaca050c1a7f7a376e0e9328730f9d96b89bfb4b364414d0be8f8fb84"


def trust_root(public, pin, test, identity):
    if test and (identity or public or pin):
        raise ValueError("test root is for isolated ad-hoc builds only")
    if not test and not public and not identity and not pin:
        return None, {"channel": "chat-only"}
    if not test and not (public and pin):
        raise ValueError("set AETHERIA_AVATAR_PUBLIC_KEY and AETHERIA_AVATAR_SHA256")
    key = Path(test or public).read_bytes()
    digest = sha256(key).hexdigest()
    if not test and (digest != pin or digest == ACCEPTANCE_SHA256):
        raise ValueError("unapproved avatar root")
    if len(key) != 65 or key[0] != 4:
        raise ValueError("expected uncompressed P-256 public point")
    # Have the system EC reader validate the point as prime256v1 SubjectPublicKeyInfo.
    der = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200") + key
    parsed = subprocess.run(["/usr/bin/openssl", "ec", "-pubin", "-inform", "DER", "-pubout",
                             "-outform", "DER"], input=der, capture_output=True)
    if parsed.returncode or parsed.stdout != der:
        raise ValueError("invalid P-256 public point")
    return key, {"channel": "acceptance" if test else "release", "sha256": digest}


def build(args):
    if (PROFILE and not IDENTITY) or (IDENTITY and not IDENTITY.startswith("Developer ID Application: ")):
        raise ValueError("Developer ID Application identity required")
    if output("git", "status", "--porcelain") or output("uname", "-m") != "arm64":
        raise ValueError("build from a clean arm64 checkout")
    key, trust = trust_root(os.getenv("AETHERIA_AVATAR_PUBLIC_KEY"), os.getenv("AETHERIA_AVATAR_SHA256"),
                            args.test_avatar_key, IDENTITY)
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
    (app/IDLE).parent.mkdir()
    run("xcrun", "clang", "-O2", "-fobjc-arc", "-DAETHERIA_IDLE_ONLY", "-mmacosx-version-min=14.0",
        "-framework", "AppKit", "-framework", "ApplicationServices", "-framework", "Security",
        ROOT/"spikes/perception/Provider.m", "-o", app/IDLE)
    for shader in ("Audit.metal", "Audit.metallib"):
        (mac/shader).rename(res/shader)
    if key:
        (res/"Avatar.p256").write_bytes(key)
    icons = out/"App.iconset"
    icons.mkdir()
    run("xcrun", "clang", "-fobjc-arc", "-framework", "Cocoa", HERE/"Icon.m", "-o", out/"icon")
    run(out/"icon", icons)
    run("iconutil", "-c", "icns", icons, "-o", res/"App.icns")
    icon_sha256 = sha256((app/ICON).read_bytes()).hexdigest()
    info = dict(CFBundleIdentifier="org.uaetheria.native", CFBundleExecutable="Aetheria", CFBundleName="U-AETHERIA",
                CFBundleIconFile="App.icns", CFBundlePackageType="APPL", CFBundleShortVersionString=VERSION,
                AetheriaAvatarTrust=trust, CFBundleVersion=output("git", "rev-list", "--count", "HEAD"), LSUIElement=True,
                LSMinimumSystemVersion="14.0", NSHighResolutionCapable=True,
                NSHumanReadableCopyright="U-AETHERIA contributors",
                NSFocusStatusUsageDescription="启用声音时检查专注状态，以便在勿扰期间保持静音。",
                NSMicrophoneUsageDescription="按住说话时使用麦克风采集本次语音，仅用于本机语音识别。",
                NSSpeechRecognitionUsageDescription="将按住说话的语音在本机识别为文字，不发送到云端。",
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
    manifest = dict(commit=head, version=VERSION, runtime=sbom, icon_sha256=icon_sha256,
                    metallib_sha256=library_hashes())
    (res/"build.json").write_text(json.dumps(manifest, indent=2))
    entitlements = out/"node.plist"
    entitlements.write_bytes(plistlib.dumps({"com.apple.security.cs.allow-jit": True}))
    for name in audit(app, icon_sha256):
        binary = app/name
        if binary != mac/"Aetheria":
            sign(binary, *(["--entitlements", entitlements] if binary == runtime/"node" and IDENTITY else []))
    # Exercise the relocated, isolated interpreter and all live text exports.
    subprocess.run([runtime/"python/bin/python3.12", "-B", "-E", "-S", "-c",
                    "import aetheria_m0.__main__, spikes.avatar.quick_chat, spikes.avatar.profile_backup, spikes.avatar.tool_sandbox, ssl, sqlite3"], cwd=runtime, check=True)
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
    report = dict(commit=head, version=VERSION, avatar_trust=trust, signature="Developer ID" if IDENTITY else "ad-hoc",
                  notarized=bool(PROFILE), icon_sha256=icon_sha256,
                  dmg_sha256=sha256(dmg.read_bytes()).hexdigest(), links=links)
    (out/"verification.json").write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("output", "python", "cache"):
        parser.add_argument("--"+flag, type=Path, required=True)
    parser.add_argument("--test-avatar-key", type=Path, help="local ad-hoc acceptance only")
    build(parser.parse_args())
