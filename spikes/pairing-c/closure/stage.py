"""Build from the installed A28 payload, patch only the staging bootstrap and sign inside out."""

import hashlib
import json
import plistlib
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
A28 = "d2b1b45b6f445039cd697c096a14fb1455795a89"


def cmd(*args):
    r = subprocess.run(
        args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True
    )
    return r.stdout.decode()


def build(out, identity, interface):
    assert re.fullmatch(r"en[0-9]+", interface)
    source = Path.home() / "Applications/U-AETHERIA.app"
    cmd("codesign", "--verify", "--deep", "--strict", source)
    out.mkdir(mode=0o700)
    app = out / "U-AETHERIA.app"
    cmd("ditto", source, app)
    contents = app / "Contents"
    res = contents / "Resources"
    manifest = res / "build.json"
    spec = json.loads(manifest.read_bytes())
    assert spec["source"] == A28
    for path, digest in spec["files"].items():
        assert (
            hashlib.sha256((res / "runtime" / path).read_bytes()).hexdigest() == digest
        )
    (out / "receipts").mkdir(mode=0o700)
    (res / "closure.json").write_text(
        json.dumps(dict(interface=interface, receipts=str(out / "receipts")))
    )
    for name in ("Bootstrap.m", "Keychain.h"):
        text = cmd("git", "show", f"{A28}:spikes/avatar/local_app/{name}")
        if name == "Bootstrap.m":
            assert text.count("int main(void) {") == 1
            text = text.replace(
                "int main(void) {", '#import "staging-entry.h"\nint main(void) {'
            )
            text = text.replace(
                "        umask(0077);",
                "        umask(0077);\n        return stageProbe();",
            )
        (out / name).write_text(text)
    cmd(
        "clang",
        "-O2",
        "-fobjc-arc",
        "-I",
        HERE,
        "-framework",
        "AppKit",
        "-framework",
        "Security",
        out / "Bootstrap.m",
        "-o",
        contents / "MacOS/U-AETHERIA",
    )
    helper = contents / "Helpers/ClosureBonjour"
    cmd(
        "clang",
        "-O2",
        "-fobjc-arc",
        "-framework",
        "Foundation",
        HERE / "staging-helper.m",
        "-o",
        helper,
    )
    approval = contents / "Helpers/ClosureApproval"
    cmd("swiftc", HERE.parent / "apple/Approval.swift", "-o", approval)
    info = contents / "Info.plist"
    data = plistlib.loads(info.read_bytes())
    data.update(
        NSLocalNetworkUsageDescription="仅在本次隔离实验中发布 Bonjour 测试服务。",
        NSBonjourServices=["_uae-spike._tcp"],
    )
    info.write_bytes(plistlib.dumps(data))

    def sign(target, ident):
        cmd(
            "codesign",
            "-f",
            "-s",
            identity,
            "--options",
            "runtime",
            "--timestamp=none",
            "-i",
            ident,
            target,
        )

    def detail(target):
        return cmd(
            "codesign", "-d", "--verbose=4", "-r-", "--entitlements", "-", target
        )

    def item(key, target, exe, ident):
        sign(target, ident)
        cmd(
            "codesign",
            "--verify",
            "--strict",
            "-R",
            f'=anchor apple generic and identifier "{ident}" and certificate leaf[subject.OU] = "962554J6D3"',
            target,
        )
        meta = detail(target)
        (out / (key + ".signature")).write_text(meta + cmd("dwarfdump", "--uuid", exe))
        entry = spec.setdefault(key, {})
        entry.update(
            path=str(exe.relative_to(contents)),
            sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
            cdhash=re.search(r"^CDHash=(\w+)", meta, re.M)[1],
        )

    pet = contents / "Helpers/AetheriaPet.app"
    item("renderer", pet, pet / "Contents/MacOS/AetheriaPet", "org.uaetheria.petwindow")
    idle = contents / "Helpers/IdleState"
    item("idle_helper", idle, idle, "org.uaetheria.local.idle")
    item("closure_bonjour", helper, helper, "org.uaetheria.spike-c2.stage.bonjour")
    item("closure_approval", approval, approval, "org.uaetheria.spike-c2.approval")
    spec.update(
        signing="Apple Development",
        closure_base_tree=cmd("git", "rev-parse", A28 + "^{tree}").strip(),
        closure_sources={
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (
                HERE / "staging-helper.m",
                HERE / "staging-entry.h",
                HERE / "stage.py",
                HERE.parent / "apple/Approval.swift",
            )
        },
    )
    manifest.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n")
    sign(app, "org.uaetheria.local")
    cmd(
        "codesign",
        "--verify",
        "--deep",
        "--strict",
        "-R",
        '=anchor apple generic and identifier "org.uaetheria.local" and certificate leaf[subject.OU] = "962554J6D3"',
        app,
    )
    (out / "main.signature").write_text(
        detail(app) + cmd("dwarfdump", "--uuid", contents / "MacOS/U-AETHERIA")
    )
    runtime = Path(spec["dependencies"]["python"]["path"]).resolve()
    (out / "python.signature").write_text(str(runtime) + "\n" + detail(runtime))
    print("inside-out seal verified", app)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3])
