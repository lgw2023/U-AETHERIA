"""Run a Q avatar job in stages. Art handoff is explicit and resumable."""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

# Keep the managed checkout free of bytecode before importing local modules.
sys.dont_write_bytecode = True
from ensure_workbench import (  # noqa: E402
    ENV,
    KEYS,
    PYTHON,
    ROOT,
    digest,
    ensure,
    local,
    outside,
    require,
    run,
)
from verify_q_onboarding import (  # noqa: E402
    activate,
    atomic,
    audit_slots,
    clean,
    job_for,
    profile,
    snapshot,
    verify,
)


def release(job):
    clean()
    run(sys.executable, ROOT / "scripts/checks/metal_guard.py", cwd=ROOT)
    previous = local(job, "release")
    if previous.exists():
        previous.rename(job / f"release-incomplete-{time.time_ns()}")
    env = dict(os.environ, AETHERIA_BUILD_SIDE_DOCK="1")
    for key in (
        "DEVELOPER_ID_APPLICATION",
        "NOTARY_KEYCHAIN_PROFILE",
        "AETHERIA_AVATAR_PUBLIC_KEY",
        "AETHERIA_AVATAR_SHA256",
    ):
        env.pop(key, None)
    python = subprocess.check_output(["uv", "python", "find", "3.12.12"], text=True).strip()
    with (job / "release.log").open("w") as log:
        run(
            sys.executable,
            ROOT / "spikes/avatar/native/release.py",
            "--output",
            job / "release",
            "--cache",
            local(ENV, "runtime-cache"),
            "--python",
            python,
            "--test-avatar-key",
            KEYS / "Avatar.p256",
            env=env,
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
        )


def launchers(job, role):
    import hashlib

    from packages import packages

    name = role["name"]
    require(re.fullmatch(r"[\w .-]{1,48}", name) and name.strip(), "invalid display name")
    ident = hashlib.sha256(str(job).encode()).hexdigest()[:12]
    state = local("q-" + ident)
    if state.exists():
        require(
            (state / "core.sqlite").is_file() and not (state / "host.sock").exists(), "profile unavailable"
        )
        for item in (job / "catalog").iterdir():
            atomic(state / item.name, item.read_bytes())
    else:
        profile(state, job / "catalog", name)
    for path, suffix in zip(packages(job, role["slug"]), (" F-P1", ""), strict=True):
        launcher = job / (name + suffix + "-U-AETHERIA体验版.command")
        script = f"""#!/bin/bash
set -eu
umask 077
d="$(cd "$(dirname "$0")" && pwd)"
state={shlex.quote(str(state))}
test -d "$state" && test ! -L "$state" || exit 1
if [ -S "$state/host.sock" ]; then
    echo "已有实例运行。请在菜单栏切换外观，或先退出。"
    exit 1
fi
tmp="$(mktemp "$state/.active.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
cp "$d/catalog/Avatar-{digest(path)}.bundledata" "$tmp"
mv -f "$tmp" "$state/ImportedStage.bundledata"
exec /usr/bin/env -i PATH=/usr/bin:/bin HOME="$state" TMPDIR="${{TMPDIR:-/tmp}}" LANG=en_US.UTF-8 AETHERIA_ENABLE_SIDE_DOCK=1 AETHERIA_STATE="$state" AETHERIA_OFFLINE=1 "$d/release/image/U-AETHERIA.app/Contents/MacOS/Aetheria" -avatarImage "$d/perch/perch.png" -expandedAvatarImage "$d/perch/rest.png" -expressionDir "$d/perch"
"""
        atomic(launcher, script.encode())
        launcher.chmod(0o700)


def overview(job):
    from PIL import Image, ImageDraw, ImageFont

    board = Image.new("RGB", (2400, 1650), "#efeaf6")
    draw = ImageDraw.Draw(board)
    draw.text(
        (64, 44),
        "U-AETHERIA    /    Q AVATAR      +      METAL",
        font=ImageFont.load_default(44),
        fill="#423452",
    )
    for i, key in enumerate(["neutral", "primary", "secondary", "stroll", "left", "lid12", "lip2", "tap"]):
        file = job / "portrait" / (key + ".bgra")
        frame = Image.frombytes("RGBA", (576, 768), file.read_bytes(), "raw", "BGRA")
        frame.thumbnail((540, 690))
        x = 48 + 580 * (i % 4)
        y = 124 + 752 * (i // 4)
        draw.rounded_rectangle((x, y, x + 558, y + 730), 24, fill="#fdfbff")
        board.paste(frame, (x + (558 - frame.width) // 2, y), frame)
        draw.text((x + 28, y + 674), key.upper(), font=ImageFont.load_default(28), fill="#5c467a")
    board.save(job / "overview.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stage",
        choices=["init-seed", "decompose-and-export", "compile-and-sign", "assemble-and-verify", "build"],
    )
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--landmarks", type=Path, help="approved source pixel coordinates in JSON")
    parser.add_argument("--slug")
    parser.add_argument("--name")
    parser.add_argument("--art-dir", type=Path)
    parser.add_argument(
        "--art-mode", choices=("codex-hybrid", "procedural-fallback"), default="codex-hybrid"
    )
    parser.add_argument("--previous", type=Path, action="append", default=[])
    args = parser.parse_args()
    if args.seed and not args.slug:
        args.slug = "q-" + digest(args.seed)[:10]
    if not args.slug:
        parser.error("specify --slug")
    job = job_for(args.slug)
    ensure()
    if Path(sys.prefix) != PYTHON.parent.parent:
        os.execv(PYTHON, [str(PYTHON), "-B", __file__, *sys.argv[1:]])
    from art import decompose, save, seed_job
    from packages import compile_and_sign

    stage = args.stage
    if stage in ("init-seed", "build"):
        if not args.seed:
            parser.error("specify --seed")
        name = args.name or args.seed.stem
        require(re.fullmatch(r"[\w .-]{1,48}", name) and name.strip(), "invalid display name")
        if args.art_mode == "codex-hybrid" and not args.landmarks:
            parser.error("production needs --landmarks for the original front")
        landmarks = json.loads(args.landmarks.read_text()) if args.landmarks else {}
        job.mkdir(parents=True)
        save(job / "before.json", snapshot())
        seed_job(job, args.seed, dict(name=name, slug=args.slug, mode=args.art_mode, landmarks=landmarks))
        print(job / "art_tasks.json", flush=True)
    role = json.loads((job / "role.json").read_text())
    require(role["slug"] == args.slug, "job identity")
    if stage in ("decompose-and-export", "build"):
        art = outside(args.art_dir) if args.art_dir else job / "redraw"
        if (art / "audit.json").exists():
            require(
                any(
                    row["sha256"] == role["seed_sha256"]
                    for row in json.loads((art / "audit.json").read_text())
                ),
                "seed not in source inventory",
            )
        decompose(job, role, art)
        audit_slots(job)
    if stage in ("compile-and-sign", "build"):
        compile_and_sign(job, args.slug)
        overview(job)
    if stage in ("assemble-and-verify", "build"):
        if role["mode"] == "procedural-fallback":
            print("Smoke test only", job)
            return
        from geometry import audit_front, verify_package
        from packages import packages

        audit_front(job)
        for path in packages(job, args.slug):
            verify_package(job, path.read_bytes())
        head = clean()
        history = [(outside(p), p.stem) for p in args.previous]
        activate(job, role, history)
        record = job / "release/verification.json"
        if not record.is_file() or json.loads(record.read_bytes()).get("commit") != head:
            release(job)
        verify(job, role)
        launchers(job, role)
    print(job)


if __name__ == "__main__":
    main()
