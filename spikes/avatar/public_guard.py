"""M2.0 public inventory contains source and synthetic tests only. No vendor payload is approved."""

import argparse
import json
from pathlib import Path
import subprocess


class Restricted(ValueError):
    pass


def check_file(path):
    if path.is_symlink():
        raise Restricted("unreviewed symlink")
    forbidden = (
        ".moc3",
        ".model3.json",
        ".motion3.json",
        ".exp3.json",
        ".physics3.json",
        ".cdi3.json",
        ".vtube.json",
        ".pose3.json",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".mp3",
        ".wav",
        ".m4a",
        ".zip",
        ".tar",
        ".gz",
        ".a",
        ".dylib",
        ".wasm",
        ".min.js",
        ".ipa",
        ".dmg",
    )
    if path.name.lower().endswith(forbidden) or path.stat().st_size > 2 * 1024**2:
        raise Restricted("unapproved release asset")
    try:
        text = path.read_bytes().decode("utf8")
    except UnicodeError as e:
        raise Restricted("unreviewed binary") from e
    if "\x00" in text or text.startswith("MOC3"):
        raise Restricted("binary payload")
    if text.lstrip().startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            return
        if isinstance(data, dict) and (
            {"FileReferences", "Curves", "PhysicsSettings"} & data.keys()
            or ("Parameters" in data and {"Type", "Version"} & data.keys())
        ):
            raise Restricted("renamed model resource")


def audit(root):
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).split(b"\0")
    for name in filter(None, paths):
        path = root / name.decode()
        try:
            check_file(path)
        except Restricted as exc:
            raise Restricted(f"{path.relative_to(root)}: {exc}") from exc


def public_bundle(app):
    # Explicit allowlist for the unsigned/public model-free shell. Signing metadata is generated locally.
    for path in app.rglob("*"):
        name = path.relative_to(app).as_posix().removeprefix("Contents/")
        if path.is_symlink():
            raise Restricted("linked resource in bundle")
        if path.is_dir():
            continue
        if name in ("Info.plist", "_CodeSignature/CodeResources"):
            continue
        if name in ("MacOS/AvatarSpike", "AvatarSpike", "MacOS/AetheriaPet"):
            names = subprocess.check_output(["nm", path])
            if b"_csmGetVersion" in names:
                raise Restricted("private native SDK build")
            continue
        raise Restricted("undeclared bundle member")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path)
    args = parser.parse_args()
    if args.bundle:
        public_bundle(args.bundle)
    else:
        audit(Path.cwd())
