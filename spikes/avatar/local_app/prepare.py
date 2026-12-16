"""Prepare the fixed, ad-hoc signed macOS application from a clean Git revision."""
import argparse
from gzip import compress
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile

from dependencies import LOCK_RESOURCE, digest, inspect

ROOT = Path(__file__).resolve().parents[3]
AVATAR = Path("spikes/avatar")
MODULES = ("pet_window", "run", "assets", "metrics", "portraits", "workshop", "workshop_link", "quick_chat",
           "resource_diagnostics", "default_install", "outfit_link", "outfit_import", "sample_archive", "static_outfits", "natural_idle", "work_motion", "base_expressions")
LOCAL = AVATAR / "local_app"


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args])


def outfit_resources(head):
    art = Path("docs/art-direction")
    indexes = (art/"qiguang-c03-review-index.json", art/"qiguang-work-closing-review-index.json")
    paths = {
        *indexes, art/"qiguang-work-book-putdown-sources.json", art/"qiguang-work-expression-sources.json",
        Path("docs/quality/qiguang-work-close-putdown-r01-2026-11-29.json"),
        AVATAR/"pet/qiguang_sample.py", AVATAR/"pet/qiguang_work_sample.py",
        AVATAR/"pet/qiguang_full_work_sample.py", AVATAR/"pet/qiguang_joined_work_sample.py", AVATAR/"art-preview/verify-review-index.py",
        AVATAR/"art-preview/pose-preview-core.js",
    }
    for index in indexes:
        records = json.loads(git("show", f"{head}:{index}"))["sources"]
        for source in records.values():
            for field in ("path", "acceptance_report"):
                path = Path(source[field])
                if not path.is_relative_to("docs") or ".." in path.parts:
                    raise ValueError(f"invalid review resource in {index}")
                paths.add(path)
    return sorted(paths)


def prepare(args):
    dest = args.output.expanduser().absolute()
    if dest.suffix != ".app" or dest.exists() or dest.resolve().is_relative_to(ROOT):
        raise ValueError("选择仓库外的新 .app 路径；保留或移走已有构建")
    recovery_dest = args.recovery_output.expanduser().absolute() if args.recovery_output else dest.with_name(
        dest.stem + "-Recovery.app")
    if (recovery_dest.suffix != ".app" or recovery_dest.exists() or recovery_dest == dest
            or recovery_dest.parent != dest.parent):
        raise ValueError("恢复工具需要同一输出目录中的新 .app 路径")
    if git("status", "--porcelain"):
        raise ValueError("请从干净提交准备可核对的应用")
    head = git("rev-parse", "HEAD").decode().strip()
    tracked = [Path(os.fsdecode(p)) for p in git("ls-tree", "-rz", "--name-only", head).split(b"\0") if p]
    core = Path("aetheria_m0")
    runtime = [p for p in tracked if (p.parent == core and p.suffix in (".py", ".mjs"))
               or (p.parent == core/"migrations" and p.suffix == ".sql")
               or (p.parent == AVATAR/"web" and p.suffix in (".html", ".js", ".css"))]
    runtime += [AVATAR / (name + ".py") for name in MODULES] + [LOCAL / "session.py", LOCAL / "dependencies.py", LOCAL / "credentials.py",
                                                                 LOCAL / "discovery.py"]
    runtime.append(core / "speech.json")
    runtime += outfit_resources(head) + [AVATAR / "deepseek_sources.json"]
    sources = [p for p in tracked if p.parent in (AVATAR/"apple", AVATAR/"pet")
               and p.suffix in (".mm", ".hpp", ".h", ".sh")] + [LOCAL / "Bootstrap.m", LOCAL / "Keychain.h", LOCAL / "DiscoveryPanel.h", Path("spikes/perception/Provider.m")]
    lock_bytes = git("show", head + ":m0/runtime/package-lock.json")
    compressed_lock = compress(lock_bytes, mtime=0)
    lock = json.loads(lock_bytes)
    pinned = lock["packages"]["node_modules/@deepseek-ai/dsh"]["version"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)
        app = stage / dest.name
        contents = app / "Contents"
        resources = contents / "Resources"
        resources.mkdir(parents=True)
        lock_path = resources / LOCK_RESOURCE
        lock_path.write_bytes(compressed_lock)
        deps = inspect(Path(sys.executable).absolute(), args.node.resolve(), args.dsh.resolve(), pinned, lock_path)
        code = resources / "runtime"
        exe = contents / "MacOS/U-AETHERIA"
        exe.parent.mkdir(parents=True)
        for base, paths in ((stage/"src", sources), (code, runtime)):
            for p in paths:
                target = base / p
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(git("show", f"{head}:{p}"))
        helpers = contents / "Helpers"
        build = ["/bin/sh", stage/"src"/AVATAR/"apple/build.sh", "macos", helpers, "pet"]
        env = dict(os.environ)
        env.pop("CUBISM_NATIVE_ROOT", None)
        if args.instrumentation:
            build.append("instrumentation")
        subprocess.run(build, env=env, check=True)
        subprocess.run(["/usr/bin/xcrun", "clang", "-O2", "-mmacosx-version-min=15.7", "-fobjc-arc",
                        "-framework", "AppKit", "-framework", "Security",
                        *(["-DPET_INSTRUMENTATION"] if args.instrumentation else []),
                        stage/"src"/LOCAL/"Bootstrap.m", "-o", exe], check=True)
        idle = helpers / "IdleState"
        subprocess.run(["/usr/bin/clang", "-O2", "-mmacosx-version-min=15.7", "-fobjc-arc", "-DAETHERIA_IDLE_ONLY",
                        *(["-DAETHERIA_IDLE_FIXTURE"] if args.instrumentation else []),
                        "-framework", "AppKit", "-framework", "ApplicationServices", "-framework", "Security",
                        stage/"src/spikes/perception/Provider.m", "-o", idle], check=True)
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", idle], check=True)
        signature = subprocess.run(["/usr/bin/codesign","-dvvv",idle], capture_output=True, text=True, check=True)
        cdhash = next(line[7:] for line in signature.stderr.splitlines() if line.startswith("CDHash="))
        renderer = helpers / "AetheriaPet.app/Contents/MacOS/AetheriaPet"
        manifest = dict(version=1, source=head, dependencies=deps, art_pack=str(args.art_pack.resolve()),
                        idle_helper=dict(path=str(idle.relative_to(contents)), sha256=digest(idle), cdhash=cdhash),
                        files={str(p): digest(code/p) for p in runtime},
                        renderer=dict(path=str(renderer.relative_to(contents)), sha256=digest(renderer),
                                      mode="instrumentation" if args.instrumentation else "web"),
                        xcode=subprocess.check_output(["xcodebuild", "-version"], text=True).strip(),
                        signing="adhoc")
        (resources/"build.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        info = dict(CFBundleExecutable=exe.name, CFBundleIdentifier="org.uaetheria.local" +
                    (".probe" if args.instrumentation else ""), CFBundleName="U-AETHERIA",
                    CFBundleVersion="1", CFBundleShortVersionString="0.1", CFBundlePackageType="APPL",
                    LSMinimumSystemVersion="15.7", NSHighResolutionCapable=True)
        (contents/"Info.plist").write_bytes(plistlib.dumps(info))
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", app], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True)
        recovery = stage / recovery_dest.name
        recovery_contents = recovery / "Contents"
        recovery_resources = recovery_contents / "Resources"
        recovery_exe = recovery_contents / "MacOS/AetheriaRecovery"
        recovery_exe.parent.mkdir(parents=True)
        recovery_runtime = [p for p in runtime if p.is_relative_to(core)]
        recovery_runtime += [LOCAL / "dependencies.py", LOCAL / "recovery_entry.py"]
        for p in recovery_runtime:
            target = recovery_resources / "runtime" / p
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(git("show", f"{head}:{p}"))
        for p in ("LICENSE", "NOTICE"):
            (recovery_resources / p).write_bytes(git("show", f"{head}:{p}"))
        (recovery_resources / LOCK_RESOURCE).write_bytes(compressed_lock)
        (recovery_resources / "build.json").write_text(json.dumps(
            dict(version=1, source=head, tree=git("rev-parse", head + "^{tree}").decode().strip(),
                 dependencies=deps, schema=25, formats=["dsh-session-log", "text-worker-v1"],
                 files={str(p): digest(recovery_resources / "runtime" / p) for p in recovery_runtime}),
            indent=2) + "\n")
        (recovery_contents / "Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleExecutable=recovery_exe.name, CFBundleIdentifier="org.uaetheria.local.recovery",
            CFBundleName="Aetheria Recovery", CFBundleVersion="1", CFBundlePackageType="APPL",
            LSMinimumSystemVersion="15.7", LSBackgroundOnly=True)))
        recovery_source = stage / "Recovery.m"
        recovery_source.write_bytes(git("show", f"{head}:{LOCAL / 'Recovery.m'}"))
        subprocess.run(["/usr/bin/xcrun", "clang", "-O2", "-fobjc-arc", "-mmacosx-version-min=15.7",
                        "-framework", "Foundation", "-framework", "Security", recovery_source, "-o", recovery_exe],
                       check=True)
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", recovery], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", recovery], check=True)
        recovery.rename(recovery_dest)
        app.rename(dest)
    print(dest)
    print(recovery_dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path.home()/"Applications/U-AETHERIA.app")
    parser.add_argument("--art-pack", type=Path, default=ROOT/"references/AI角色素材精选_八模型_2026-11-24")
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--recovery-output", type=Path)
    parser.add_argument("--instrumentation", action="store_true", help="separate private native acceptance build")
    prepare(parser.parse_args())
