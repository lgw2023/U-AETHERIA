"""Exercise the signed host and its own Host/Core in a private profile."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import closing, suppress
from datetime import datetime
from pathlib import Path

# Keep the managed checkout free of bytecode before importing local modules.
sys.dont_write_bytecode = True
from ensure_workbench import (  # noqa: E402
    GLOBAL,
    NATIVE,
    OUT,
    PYTHON,
    ROOT,
    digest,
    ensure,
    local,
    require,
    run,
)

sys.path.insert(0, str(ROOT))
from aetheria_m0.__main__ import request  # noqa: E402
from aetheria_m0.store import Store  # noqa: E402


def snapshot():
    result = {}
    for folder in GLOBAL[:2]:
        for p in sorted((folder / "skills").rglob("*")):
            result[str(p)] = [
                p.lstat().st_mtime_ns,
                os.readlink(p) if p.is_symlink() else digest(p) if p.is_file() else None,
            ]
    return result


def clean():
    require(not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT), "dirty checkout")
    run(sys.executable, ROOT / "spikes/avatar/public_guard.py", cwd=ROOT)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def job_for(slug):
    require(re.fullmatch("[a-z0-9][a-z0-9_-]{0,47}", slug), "invalid slug")
    p = local(OUT, "q-avatar", slug)
    if p.exists():
        require(
            not any(
                q.is_symlink()
                for q in p.rglob("*")
                if q.relative_to(p).parts[0].split("-incomplete-")[0] != "release"
            ),
            "linked job",
        )
    return p


def audit_slots(job):
    slots = job / "perch"
    for pose, names in [("perch", "happy blink curious"), ("rest", "happy blink listening thinking")]:
        require(
            digest(slots / (pose + ".png"))
            == digest(job / ("qiguang-perch-peek.png" if pose == "perch" else "qiguang-dock-rest.png")),
            pose,
        )
        for name in names.split():
            require((slots / f"{pose}-{name}.png").is_file(), name)
    with (job / "perch.log").open("w") as log:
        run(
            "bash",
            ROOT / "spikes/avatar/side-dock/build.sh",
            "--audit-expressions",
            slots,
            env=dict(os.environ, PERCH_ART_DIR=str(job)),
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    require(
        "Loaded 7 of 7 supplied slots" in (job / "perch.log").read_text()
        and (slots / "expressions-real.png").exists(),
        "nine slots",
    )


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def profile(state, catalog, name):
    require(len(os.fsencode(state / "host.sock")) <= 103, "shorter state path needed")
    state.mkdir(mode=0o700, exist_ok=True)
    require(
        not (state / "host.sock").exists() and not (state / "core.sqlite").exists(),
        "profile already in use",
    )
    for p in catalog.iterdir():
        shutil.copyfile(p, state / p.name)
    with closing(Store(state / "core.sqlite")) as store:
        key = store.identity.create({"display_name": name})["character_id"]
        chat = store.conversations.create(key)
        binding = dict(core=str(state), character_id=key, conversation_id=chat["conversation_id"])
    (state / "Desktop").mkdir()
    atomic(state / "Desktop/chat-binding.json", json.dumps(binding).encode())


def executable(job):
    return job / "release/image/U-AETHERIA.app/Contents/MacOS/Aetheria"


def activate(job, role, history):
    from packages import packages, pair

    catalog = job / "catalog"
    catalog.mkdir(exist_ok=True)
    paths = packages(job, role["slug"])
    for path, label in [*history, (paths[0], role["name"] + " F-P1"), (paths[1], role["name"])]:
        payload = pair(path)
        dest = catalog / f"Avatar-{digest(path)}.bundledata"
        atomic(dest, payload)
        atomic(dest.with_suffix(".bundledata.name"), label.encode())
        if path == paths[1]:
            atomic(catalog / "ImportedStage.bundledata", payload)


def preflight(job, role):
    from packages import packages, pair

    catalog = job / "catalog"
    paths = packages(job, role["slug"])
    for path in paths:
        require(pair(path) == (catalog / f"Avatar-{digest(path)}.bundledata").read_bytes(), "stage pair")
    require((catalog / "ImportedStage.bundledata").read_bytes() == pair(paths[1]), "default stage")
    for item in catalog.glob("Avatar-*.bundledata"):
        data = item.read_bytes()
        require(
            item.stem == "Avatar-" + hashlib.sha256(data[1 + data[0] :]).hexdigest()
            and 0 < len(item.with_suffix(".bundledata.name").read_bytes()) <= 256,
            "catalog identity",
        )
        with item.open("rb") as stream:
            run(
                executable(job),
                "--check-avatar",
                stdin=stream,
                timeout=15,
                env={"PATH": "/usr/bin:/bin", "TMPDIR": tempfile.gettempdir()},
            )


def summarize(rows):
    elapsed = rows[-1]["seconds"] - rows[0]["seconds"]
    require(
        elapsed >= 180 and len(rows) >= 37 and rows[-1]["frames"] > rows[0]["frames"],
        "incomplete observation",
    )
    cpu = {}
    peak = {}
    for i, label in enumerate(("Desktop", "Host", "Core")):
        cpu[label] = (rows[-1]["usage"][i][1] - rows[0]["usage"][i][1]) / elapsed / 1e7
        peak[label] = max(r["usage"][i][2] for r in rows) / 2**20
    steady = max(r["usage"][0][0] for r in rows) / 2**20
    pool = max(r["pool"] for r in rows) / 2**20
    passed = (
        max(peak.values()) <= 500
        and steady <= 300
        and 0 < pool <= 24
        and min(cpu.values()) >= 0
        and sum(cpu.values()) < 1.2
    )
    return dict(
        start=rows[0]["at"],
        end=rows[-1]["at"],
        seconds=elapsed,
        samples=len(rows),
        cpu=cpu,
        cpu_total=sum(cpu.values()),
        lifetime_mib=peak,
        desktop_mib=steady,
        pool_mib=pool,
        passed=passed,
    )


async def observe(job, role, state):
    run("xcrun", "clang", NATIVE / "dock_sample.c", "-o", job / "sample")
    profile(state, job / "catalog", role["name"])
    slots = job / "perch"
    env = dict(
        PATH="/usr/bin:/bin",
        HOME=str(state),
        TMPDIR=tempfile.gettempdir(),
        AETHERIA_Q_AUDIT="1",
        AETHERIA_Q_FRAME="1",
        AETHERIA_STATE=str(state),
        AETHERIA_OFFLINE="1",
        AETHERIA_ENABLE_SIDE_DOCK="1",
    )
    with (job / "native.log").open("w") as log:
        child = subprocess.Popen(
            [
                executable(job),
                "-avatarImage",
                slots / "perch.png",
                "-expandedAvatarImage",
                slots / "rest.png",
                "-expressionDir",
                slots,
            ],
            env=env,
            stdout=log,
            stderr=log,
            cwd=job,
        )
    rows = []
    try:
        await asyncio.sleep(22)
        require((state / "presented.bgra").is_file(), "missing native frame during warmup")
        report = await request(state, "status")
        pids = [child.pid, report["host_pid"], report["core_pid"]]
        binding = json.loads((state / "Desktop/chat-binding.json").read_text())
        require(binding.pop("core") == str(state), "binding root")
        await request(state, "conversation_status", **binding)
        start = time.monotonic()
        for step in range(37):
            await asyncio.sleep(max(0, start + step * 5 - time.monotonic()))
            usage = [
                list(map(int, row.split()))
                for row in subprocess.check_output(
                    [job / "sample", *map(str, pids)], text=True
                ).splitlines()
            ]
            tick = time.monotonic()
            if not step:
                start = tick
            report = await request(state, "status")
            desktop = report["desktop"]
            require(
                pids == [desktop["pid"], report["host_pid"], report["core_pid"]]
                and desktop["visible"]
                and desktop["transparent"]
                and desktop["pool_peak"] > 0,
                "stage not live",
            )
            rows.append(
                dict(
                    at=datetime.now().astimezone().isoformat(),
                    seconds=tick - start,
                    pids=pids,
                    usage=usage,
                    pool=desktop["pool_peak"],
                    frames=desktop["frames"],
                )
            )
            atomic(job / "samples.json", json.dumps(rows, indent=2).encode())
        await request(state, "stop")
        require(
            await asyncio.to_thread(child.wait, 15) == 0 and not (state / "host.sock").exists(),
            "unclean shutdown",
        )
        for pid in pids:
            with suppress(ProcessLookupError):
                os.kill(pid, 0)
                raise RuntimeError(f"residual pid {pid}")
        require(
            "Q dock presented dual=1 slots=7" in (job / "native.log").read_text(),
            "dock registration failed",
        )
        from geometry import render_check

        frame = (state / "presented.bgra").read_bytes()
        token = re.search(
            r"Q frame (\d+) ([\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+) (presented|redraw)",
            (job / "native.log").read_text(),
        )
        require(token and (float(token[2]) > 0 or token[7] == "redraw"), "no presented neutral frame")
        atomic(job / "presented.bgra", frame)
        render_check(job, frame, "presented", float(token[4]))
        return dict(
            summarize(rows),
            clean_exit=True,
            dock_slots=9,
            drawable=token[1],
            presented_at=float(token[2]),
            frame_source=token[7],
        )
    finally:
        if child.poll() is None:
            with suppress(Exception):
                await request(state, "stop")
                await asyncio.to_thread(child.wait, 10)
            if child.poll() is None:
                child.terminate()
                child.wait(10)


def verify(job, role):
    head = clean()
    binary = executable(job)
    build = json.loads((binary.parents[1] / "Resources/build.json").read_bytes())
    require(
        build["commit"] == head
        and build["metallib_sha256"]["Audit.metallib"]
        == digest(binary.parents[1] / "Resources/Audit.metallib"),
        "host mismatch",
    )
    run("codesign", "--verify", "--deep", "--strict", binary.parents[2])
    audit_slots(job)
    preflight(job, role)
    with tempfile.TemporaryDirectory(prefix="qa-", dir="/tmp") as temp:
        report = asyncio.run(observe(job, role, Path(temp).resolve()))
    from geometry import comparison

    comparison(job, role["slug"])
    report.update(
        commit=head,
        host_commit=build["commit"],
        global_unchanged=snapshot() == json.loads((job / "before.json").read_text()),
        clean=clean() == head,
    )
    atomic(job / "acceptance.json", json.dumps(report, indent=2).encode())
    print(json.dumps(report, indent=2))
    require(report["passed"] and report["global_unchanged"] and report["clean"], "acceptance failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    args = parser.parse_args()
    ensure()
    if Path(sys.prefix) != PYTHON.parent.parent:
        os.execv(PYTHON, [str(PYTHON), "-B", __file__, *sys.argv[1:]])
    folder = job_for(args.slug)
    verify(folder, json.loads((folder / "role.json").read_text()))
