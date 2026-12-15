"""Build a machine-local signed bundle using two clean git trees and SSD1 inputs."""

import json
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import sys


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def snapshot(tree, root, folders):
    if run("git", "-C", tree, "status", "--porcelain"):
        raise ValueError("dirty build input")
    sha = run("git", "-C", tree, "log", "-1", "--format=%H %T")
    for name in run("git", "-C", tree, "ls-files", "--", *folders).splitlines():
        target = root / name
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(tree / name, target)
    return sha


def build():
    out, host, *inputs = map(Path, sys.argv[1:])
    if len(inputs) != 9 or not all(p.exists() for p in inputs):
        raise ValueError("need nine local inputs")
    base = Path.cwd()
    native = base / "adapters/native"
    app = out / "Qiguang-PT01.app"
    contents = app / "Contents"
    mac = contents / "MacOS"
    res = contents / "Resources"
    mac.mkdir(parents=True)
    res.mkdir()
    data = dict(
        CFBundleExecutable="Qiguang",
        CFBundleName="栖光 PT01",
        CFBundleIdentifier="org.uaetheria.qiguang.pt01",
        CFBundleVersion="37.1",
        CFBundleShortVersionString="37.1",
        CFBundlePackageType="APPL",
        LSUIElement=True,
    )
    (contents / "Info.plist").write_bytes(plistlib.dumps(data))
    version = dict(
        studio=snapshot(
            base, res / "studio-src", ["adapters", "studio", "schema", "web"]
        ),
        main=snapshot(
            host,
            res / "host-src",
            [
                "aetheria_m0",
                "spikes/avatar/quick_chat.py",
                "spikes/avatar/assets.py",
                "spikes/avatar/workshop_link.py",
            ],
        ),
        main_dirty=False,
        studio_dirty=False,
    )
    (res / "version.json").write_text(json.dumps(version))
    run("bash", native / "build30.sh", out / "build", host)
    shutil.copy2(out / "build/Companion", mac / "Companion")
    run(
        "xcrun",
        "clang",
        "-fobjc-arc",
        "-framework",
        "Foundation",
        native / "Launcher.m",
        "-o",
        mac / "Qiguang",
    )
    run("xcrun", "clang", "-fobjc-arc", "-framework", "AVFoundation",
        "-framework", "Foundation", native / "Speech.m", "-o", mac / "Speech")
    run("codesign", "--force", "--sign", "-", mac / "Speech")
    # Private inputs stay on the machine and are never part of the review ZIP.
    deps = [
        p
        for p in os.environ["PYTHONPATH"].split(":")
        if p.startswith("/Volumes/SSD1/") and "/.codex/" not in p
    ]
    quote = shlex.quote
    settings = "".join(
        f"export {k}={quote(os.environ[k])}\n"
        for k in ("R28_AUDIO", "WAVE_PSD", "MOTION_ROOT", "FACE")
    )
    (res / "start.zsh").write_text(f"""set -eu
umask 077
r=${{0:A:h}}
case "$1" in quiet|missing|waiting|fulla|fullb|fullc|edita|editb|editc|comforter|silent|paired|care|chain|stress|muted|sweepstop|sweepinput|sweepsend|sweepswitch|sweeprevoke|sweepend|wide|attentive|gentle|context|comfort|study|hands|palm|middle|little|cold|returnvoice|retire|matrixa|matrixb|matrixc|historya|historyb|emotions|phrases|company|variety|cut|rhythm|compact|regular|reflow|race|rapid|natural|edge|dialogue|normal|window|views|interrupt|scope|lifecycle|smoke|live|matrix|recovery|handoff|small|medium|timeout|thinkquit|audioquit|initial|loadfail|windowclose|webgone|crash|forced) mode=$1;; *) mode=live;; esac
runs={quote(str(out.resolve()))}/runs
mkdir -p "$runs"
session=$(mktemp -d "$runs/$mode.XXXXXXXX")
export HOME="$session" TMPDIR="$session" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$r/host-src/spikes/avatar:$r/host-src:$r/studio-src:$r/studio-src/adapters/loco:$r/studio-src/adapters/webgl2:"{quote(":".join(deps))}
export QG_HALF={quote(os.environ["QG_HALF"])}
export QG_LOCAL_WRITER="$r/../MacOS/Speech"
{settings}cd "$r/studio-src"
exec {quote(sys.executable)} -B -m adapters.native.interactive {shlex.join(map(str, inputs))} "$r/../MacOS/Companion" "$r/host-src" "$session/run" "$mode" >"$session/session.log" 2>&1
""")
    run("codesign", "--force", "--sign", "-", app)
    run("codesign", "--verify", "--deep", "--strict", app)
    print(app, version)


if __name__ == "__main__":
    build()
