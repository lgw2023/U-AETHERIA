"""Second on-device trial on the same installation. Wait for operator decisions."""

import argparse
import asyncio
import os
from pathlib import Path
import tempfile
import time

from macos_trial import (
    build_fixture,
    measure,
    provider,
    publish,
    receive,
    request,
    send,
    terminal,
    test_host,
    wait_for,
)


async def run(args):
    results = {}

    def record(k, v):
        results[k] = v
        publish(args.output, results)
        print(k, flush=True)

    with tempfile.TemporaryDirectory(prefix="l1-scoped-") as t, provider() as endpoint:
        root = Path(t)
        async with test_host(args, endpoint.server_address[1]) as h:
            await request(args.state, "perception_settings")
            print(
                "Waiting for separate product grants and the named synthetic window.",
                flush=True,
            )

            def eligible(s):
                return s["fixture_rule"] and all(
                    s["versions"][c][0] == "granted"
                    for c in (
                        "frontmost_app",
                        "idle_state",
                        "window_metadata",
                        "window_title",
                    )
                )

            await wait_for(lambda: measure(h), eligible, args.wait)
            binary = await asyncio.to_thread(build_fixture, root, 0)
            fixture = await asyncio.create_subprocess_exec(
                binary, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE
            )

            def sample(s, cat):
                return next(
                    (r for r in reversed(s["recent"]) if r["category"] == cat), {}
                )

            try:
                await wait_for(
                    lambda: receive(fixture.stdout),
                    lambda r: r.get("event") == "ready",
                    10,
                )
                fixture.stdin.write(b"activate\n")
                await fixture.stdin.drain()
                await wait_for(
                    lambda: measure(h),
                    lambda s: sample(s, "frontmost_app").get("fixture") == 0,
                    10,
                )
                record("scoped_app", True)
                try:
                    hit = await wait_for(
                        lambda: measure(h),
                        lambda s: (
                            sample(s, "window_metadata").get("fixture_window")
                            and sample(s, "window_title").get("expected_fixture_title")
                        ),
                        10,
                    )
                    record(
                        "named_window",
                        {
                            "metadata": True,
                            "title": True,
                            "versions": {
                                c: hit["versions"][c][1]
                                for c in ("window_metadata", "window_title")
                            },
                        },
                    )
                except TimeoutError:
                    s = await measure(h)
                    record(
                        "named_window",
                        {
                            "metadata": False,
                            "title": False,
                            "provider_states": s["providers"],
                            "suppression": s["suppression_reasons"],
                        },
                    )
                before = time.time_ns() // 1000000
                # Only the fixture's own standard button can receive this synthetic test click.
                fixture.stdin.write(b"test-click\n")
                await fixture.stdin.drain()
                print(
                    "Timing the synthetic fixture button and native idle transition.",
                    flush=True,
                )
                try:
                    clicked = await wait_for(
                        lambda: receive(fixture.stdout),
                        lambda r: r["event"] == "user_input" and r["wall_ms"] >= before,
                        args.input_wait,
                    )
                    record("fixture_button_delivered", True)
                    active = await wait_for(
                        lambda: measure(h),
                        lambda s: (
                            sample(s, "idle_state").get("idle_state") == "active"
                            and sample(s, "idle_state")["observed_at"] >= before
                        ),
                        5,
                    )
                    idle = await wait_for(
                        lambda: measure(h),
                        lambda s: (
                            sample(s, "idle_state").get("idle_state") == "idle"
                            and sample(s, "idle_state")["observed_at"]
                            >= clicked["wall_ms"] + 8000
                        ),
                        30,
                    )
                    record(
                        "idle",
                        {
                            "active": sample(active, "idle_state")["idle_state"],
                            "idle": sample(idle, "idle_state")["idle_state"],
                            "threshold_ms": 8000,
                            "lag_after_threshold_ms": sample(idle, "idle_state")[
                                "received_at"
                            ]
                            - clicked["wall_ms"]
                            - 8000,
                        },
                    )
                except TimeoutError:
                    record(
                        "idle",
                        {
                            "actual_state": sample(await measure(h), "idle_state").get(
                                "idle_state"
                            ),
                            "timed_transition": False,
                        },
                    )
                exiting = time.time_ns() // 1000000
                await terminal(fixture)
                await wait_for(
                    lambda: measure(h),
                    lambda s: (
                        (
                            sample(s, "frontmost_app").get("observed_at", 0) >= exiting
                            and sample(s, "frontmost_app").get("fixture") != 0
                        )
                        or (
                            s["suppression_reasons"].get("frontmost_app")
                            == "app_unknown"
                            and not sample(s, "frontmost_app")
                        )
                    ),
                    15,
                )
                record("terminated_app_reconciled", True)
                record(
                    "loopback_requests_before_manual_chat",
                    sum(endpoint.requested.values()),
                )
                print(
                    "Ready for lifecycle experiments. Revoke in Settings when finished.",
                    flush=True,
                )
                revoked = await wait_for(
                    lambda: measure(h),
                    lambda s: all(r[0] == "revoked" for r in s["versions"].values()),
                    args.wait,
                )
                await send(h.stdin, {"method": "verify_late_fixture"})
                late = await receive(h.stdout)
                assert late.get("result") == {
                    "accepted": False,
                    "reason": "invalid_grant",
                }
                record("late_native_callback", late["result"])
                status = await request(args.state, "status")
                record(
                    "revocation",
                    {
                        "recent": len(revoked["recent"]),
                        "helpers": len(status["perception_helper_pids"]),
                        "versions": revoked["versions"],
                    },
                )
                assert not revoked["recent"] and not status["perception_helper_pids"]
                if not (
                    results["named_window"]["metadata"]
                    and results["named_window"]["title"]
                ):
                    raise RuntimeError("named synthetic window was not observed")
                if results["idle"].get("idle") != "idle":
                    raise RuntimeError("timed native idle transition was not observed")
            finally:
                await terminal(fixture)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("node", "dsh", "state", "output"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--wait", type=int, default=1800)
    p.add_argument("--input-wait", type=int, default=120)
    os.umask(0o077)
    asyncio.run(run(p.parse_args()))
