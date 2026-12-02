"""Exercise idle admission through the Core while a real DSH route is running."""
import argparse
import asyncio
import json
from pathlib import Path

from aetheria_m0.core import valid_id
from aetheria_m0.identity import new_id
from m0.tests.proactive_generation_races import scenario
from m0.tests.test_memory import source


async def run(dsh):
    async with scenario(dsh) as s:
        bg = s.core.continuous
        def command(name, **args):
            return bg.command(s.scope, "cognition_" + name, {**s.scope._asdict(), **args}, valid_id)
        checks = []
        def denied(reason):
            bg.tick()
            status = command("status")
            assert not bg.active and not status["used"] and not status["sent"], (reason, status)
            assert not s.endpoint.requests
            checks.append(reason)
        command("mode", mode="local", revision=command("status")["revision"])
        grant = command("review", maximum=1, days=1)
        command("authorize", maximum=1, days=1, review=grant["review"])
        source(s.core.store, s.scope, new_id(), "我喜欢喝绿茶。")
        denied("no_surface")
        s.delivery("presence", available=True, cognition_idle=False)
        denied("editing")
        s.pulse()
        s.policy.presence.lease_until = s.policy.monotonic()
        denied("lease_expired")
        s.pulse()
        minute = s.policy.calendar(s.policy.clock())
        minute = minute.hour * 60 + minute.minute
        s.change({**s.basic, "quiet_start": (minute - 1) % 1440, "quiet_end": (minute + 2) % 1440})
        denied("quiet_hours")
        s.change(s.basic)
        s.change({"pause_minutes": 60})
        denied("companion_paused")
        s.change({"pause_minutes": 0})
        assert bg.available(s.scope, bg.clock())
        s.core.runtime_state = "starting"
        denied("service_starting")
        s.core.runtime_state = "ready"
        route = s.core.config.state / "live-route.json"
        saved = route.read_bytes()
        route.unlink()
        denied("route_removed")
        route.write_bytes(saved)
        denied("restoring_service_requires_new_grant")
        status = command("status")
        assert status["maximum"] == 0 and status["items"][0]["status"] == "revoked"
        return dict(cases=checks, admissions=0, loopback_http=0, real_provider_http=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(asyncio.run(run(args.dsh)), indent=2))
