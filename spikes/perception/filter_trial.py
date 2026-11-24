"""Verify exclusion and missing app identity on the already authorized test installation."""

import argparse
import asyncio
from contextlib import asynccontextmanager, closing
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

from macos_trial import (
    HERE,
    build_fixture,
    publish,
    receive,
    request,
    terminal,
    wait_for,
)

CATEGORIES = ("frontmost_app", "idle_state", "window_metadata", "window_title")


@asynccontextmanager
async def fixture(binary):
    proc = await asyncio.create_subprocess_exec(
        binary, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE
    )
    try:
        await wait_for(
            lambda: receive(proc.stdout), lambda r: r.get("event") == "ready", 10
        )
        yield proc
    finally:
        await terminal(proc)


async def foreground_status(proc, state, *, bundled):
    # AX button presses and helper replacement can change which application is
    # frontmost. Only count Core states while the test window owns the desktop.
    proc.stdin.write(b"foreground\n")
    await proc.stdin.drain()
    receipt = await wait_for(
        lambda: receive(proc.stdout), lambda r: r.get("event") == "foreground", 2
    )
    if not receipt["available"]:
        raise RuntimeError("requires the unlocked originating login session")
    if receipt["bundle_known"] != bundled:
        raise RuntimeError("fixture application identity differs from trial")
    if not receipt["frontmost"]:
        proc.stdin.write(b"activate\n")
        await proc.stdin.drain()
        return None
    return await request(state, "status")


async def trial(state, output, *, settings_only=False):
    result = {}
    status = await request(state, "status")
    if settings_only and (
        status.get("perception_helper_pids")
        or any(v not in ("off", "revoked") for v in status["perception"].values())
    ):
        raise RuntimeError("Settings-only trial requires all capture off or revoked")
    if not settings_only and set(status.get("perception_helper_pids", {})) != set(
        CATEGORIES
    ):
        raise RuntimeError("requires four active grants on the isolated installation")
    with closing(
        sqlite3.connect(
            (state / "core.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:

        def fixture_excluded():
            return bool(
                db.execute(
                    "SELECT 1 FROM perception_rules WHERE bundle_id=? AND rule='exclude'",
                    ("org.uaetheria.perception-fixture-a",),
                ).fetchone()
            )

        if fixture_excluded():
            raise RuntimeError("fixture already excluded, preserving existing rule")
        await request(state, "perception_settings")
        settings = subprocess.check_output(
            ["pgrep", "-P", str(status["host_pid"]), "-x", "Settings"], text=True
        ).strip()
        if not settings.isdecimal():
            raise RuntimeError("missing isolated Settings")
        with tempfile.TemporaryDirectory(prefix="l1-filters-") as tmp:
            root = Path(tmp)
            driver = root / "settings-control"
            await asyncio.to_thread(
                subprocess.run,
                [
                    "clang",
                    "-fobjc-arc",
                    "-Werror",
                    "-framework",
                    "AppKit",
                    "-framework",
                    "ApplicationServices",
                    HERE / "SettingsDriver.m",
                    "-o",
                    driver,
                ],
                check=True,
            )
            if settings_only:
                try:
                    await asyncio.to_thread(
                        subprocess.run, [driver, settings, "exclude"], check=True
                    )
                    async with asyncio.timeout(6):
                        while not fixture_excluded():
                            await asyncio.sleep(0.1)
                finally:
                    await asyncio.to_thread(
                        subprocess.run, [driver, settings, "unexclude"], check=True
                    )
                async with asyncio.timeout(6):
                    while fixture_excluded():
                        await asyncio.sleep(0.1)
                final = await request(state, "status")
                if (
                    final["perception"] != status["perception"]
                    or final["perception_helper_pids"]
                ):
                    raise RuntimeError("editing rules changed capture status")
                publish(
                    output,
                    {
                        "added": True,
                        "removed": True,
                        "helpers": 0,
                        "grant_states_unchanged": True,
                    },
                )
                return

            binary = await asyncio.to_thread(build_fixture, root, 0)
            unknown = root / "UnbundledFixture"
            shutil.copy2(binary, unknown)
            async with fixture(binary) as known:

                def allowed(s):
                    return s and all(s["perception"][c] == "active" for c in CATEGORIES)

                def suppressed(s):
                    return s and all(
                        s["perception"][c] == "sensitive_context_suppressed"
                        for c in CATEGORIES
                    )

                async def current():
                    return await foreground_status(known, state, bundled=True)

                await wait_for(current, allowed, 12)
                result["known_fixture_all_four_active"] = True
                publish(output, result)
                try:
                    await asyncio.to_thread(
                        subprocess.run, [driver, settings, "exclude"], check=True
                    )
                    excluded = await wait_for(current, suppressed, 12)
                    if not fixture_excluded():
                        raise RuntimeError("missing committed fixture exclusion")
                    result["excluded_fixture_states"] = excluded["perception"]
                    publish(output, result)
                finally:
                    if fixture_excluded():
                        await asyncio.to_thread(
                            subprocess.run, [driver, settings, "unexclude"], check=True
                        )
                    async with asyncio.timeout(8):
                        while fixture_excluded():
                            await asyncio.sleep(0.1)
                    result["original_exclusion_restored"] = True
                    publish(output, result)
                before = excluded["perception_helper_pids"]
                await wait_for(
                    lambda: request(state, "status"),
                    lambda s: all(
                        s["perception_helper_pids"].get(c) not in (None, before[c])
                        for c in CATEGORIES
                    ),
                    12,
                )
                try:
                    restored = await wait_for(current, allowed, 12)
                except TimeoutError:
                    result["after_removal_states"] = (await request(state, "status"))[
                        "perception"
                    ]
                    publish(output, result)
                    raise
                result["after_removal_states"] = restored["perception"]
                result["replaced_helpers"] = len(before)
                publish(output, result)
            async with fixture(unknown) as proc:
                missing = await wait_for(
                    lambda: foreground_status(proc, state, bundled=False),
                    lambda s: (
                        s
                        and s["perception"]["idle_state"] == "active"
                        and all(
                            s["perception"][c] == "sensitive_context_suppressed"
                            for c in (
                                "frontmost_app",
                                "window_metadata",
                                "window_title",
                            )
                        )
                    ),
                    10,
                )
            result.update(
                unbundled_frontmost_identity_known=False,
                unknown_identity_states=missing["perception"],
            )
            publish(output, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--settings-only",
        action="store_true",
        help="verify native add/remove controls while all grants are off",
    )
    args = parser.parse_args()
    os.umask(0o077)
    asyncio.run(trial(args.state, args.output, settings_only=args.settings_only))
