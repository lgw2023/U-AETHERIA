"""Create a private, ad-hoc H01 app beside separately issued H01 and C03 pairs."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from spikes.avatar.native import release


def build(args):
    os.umask(0o077)
    if release.IDENTITY or release.PROFILE or any(os.getenv(k) for k in (
            "AETHERIA_AVATAR_PUBLIC_KEY", "AETHERIA_AVATAR_SHA256")):
        raise ValueError("local candidate only; use a clean build environment")
    root = args.delivery.resolve(strict=True)
    work = args.work.resolve()
    if (root.is_relative_to(release.ROOT) or work.is_relative_to(release.ROOT)
            or work.is_relative_to(root) or root.stat().st_mode & 0o077
            or root.stat().st_uid != os.getuid()):
        raise ValueError("use separate private output and build directories outside Git")
    name = "U-AETHERIA H01.app"
    if (root/name).exists() or (root/name).is_symlink():
        raise FileExistsError(name)
    head = release.output("git", "rev-parse", "HEAD")
    if release.output("git", "status", "--porcelain"):
        raise ValueError("clean checkout required")
    work.mkdir(parents=True)
    run = release.run
    run("bash", HERE.parent/"build-issuer.sh", work)
    pins = {}
    for role, path in (("h01", root/"qiguang-h01.avatar"), ("c03", root/"C03/stage.avatar")):
        public = args.trust.resolve()/(role+".pub")
        # Issuer also checks the digest against the independent, reviewed release anchor.
        point = public.read_bytes()
        pin = sha256(point).hexdigest()
        snapshot = work/(role+".pub")
        snapshot.write_bytes(point)
        run(work/"issuer", "verify", role, snapshot, pin, path)
        pins[role] = pin

    # The standard DMG is built and verified before assembling the separate app.
    base = work/"default"
    release.build(argparse.Namespace(output=base, python=args.python, cache=args.cache, test_avatar_key=None))
    default = base/"image/U-AETHERIA.app"
    data = (default/"Contents/MacOS/Aetheria").read_bytes()
    if any(token in data for token in (b"HSTAGE1", b"HNativeStage", b"libpng", b"AETHERIA_ENABLE_H_STAGE")):
        raise ValueError("unexpected default host dependency")
    native = work/"native"
    run("bash", HERE/"build.sh", native, work/"h01.pub", "-DAETHERIA_H_CANDIDATE")
    app = work/name
    shutil.copytree(default, app)
    contents = app/"Contents"
    res = contents/"Resources"
    shutil.copy2(native/"Aetheria", contents/"MacOS/Aetheria")
    shutil.copyfile(native/"Stage.metal", res/"Stage.metal")
    png = Path(release.output("pkg-config", "--variable=prefix", "libpng"))
    shutil.copyfile(png/"LICENSE", res/"libpng-LICENSE")
    shutil.copyfile(work/"c03.pub", res/"Avatar.p256")
    info = contents/"Info.plist"
    values = plistlib.loads(info.read_bytes())
    values.update(CFBundleIdentifier="org.uaetheria.native.h01", CFBundleName="U-AETHERIA H01",
                  LSMinimumSystemVersion="26.0", AetheriaAvatarTrust=dict(channel="release", sha256=pins["c03"]))
    info.write_bytes(plistlib.dumps(values))
    record = res/"build.json"
    manifest = json.loads(record.read_text())
    manifest.update(appearance="qiguang-h01", appearance_version="1.0", anchors=pins,
                    libpng=release.output("pkg-config", "--modversion", "libpng"))
    record.write_text(json.dumps(manifest, indent=2)+"\n")
    release.sign(app)
    run("codesign", "--verify", "--deep", "--strict", app)
    release.audit(app)
    if head != release.output("git", "rev-parse", "HEAD") or release.output("git", "status", "--porcelain"):
        raise ValueError("checkout changed")
    app.rename(root/name)
    print(json.dumps(dict(commit=head, anchors=pins, app=name, signature="ad-hoc")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("delivery", "work", "trust", "python", "cache"):
        parser.add_argument("--"+key, type=Path, required=True)
    build(parser.parse_args())
