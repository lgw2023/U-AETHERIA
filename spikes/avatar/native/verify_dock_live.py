"""Opt-in, local-only native SSE regression. Never inherit developer credentials."""

import argparse
import asyncio
from contextlib import closing, suppress
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading

from verify_dock import ROOT, fixtures, request, seed
from aetheria_m0.identity import Scope
from aetheria_m0.live import BASE_CATEGORIES
from aetheria_m0.service_settings import document
from aetheria_m0.store import Store
from m0.tests.identity_integration import history
from m0.tests.provider import provider
from m0.tests.test_memory import source


async def exercise(args, endpoint):
    if not __debug__:
        raise RuntimeError("verification requires assertions")
    out = args.output.resolve()
    if ROOT == out or ROOT in out.parents:
        raise ValueError("use a new private directory outside the checkout")
    out.mkdir(mode=0o700)
    state = out / "core"
    state.mkdir(mode=0o700)
    scope, _ = seed(state)
    # Seed a pending candidate before launch. The live schema pipeline
    # cannot extract synchronously. Only the running Core may review it.
    with closing(Store(state / "core.sqlite")) as store:
        bound = Scope(store.identity.owner_id, **scope)
        event = source(store, bound, "schedule", "我的工作日是周一")
        candidate = store.memory.extract(bound.character_id, event)["candidate_id"]
        assert candidate
    slots = out / "slots"
    fixtures(slots)
    draft = dict(version=2, reply_schema="natural_chat_v1", role_schema="semantic_roles_v1",
                 service="Dock fixture", endpoint=f"http://127.0.0.1:{endpoint.server_port}",
                 model="deepseek-flash", provider="deepseek-official", data_categories=BASE_CATEGORIES,
                 credential_ref="AETHERIA_ABSENT_KEY", max_calls=8, max_output_tokens=256)
    _, route = document(draft)
    assert route.public["mode"] == "local_fixture"
    (state / "live-route.json").write_bytes(document(draft, True, route.grant)[0])
    release = threading.Event()

    def split():
        yield "<face:wa"
        yield "rm_laugh>收到。"
        release.wait(15)
        yield "明白啦"

    endpoint.streams["我喜欢茉莉花茶"] = split
    cancel = endpoint.hold("cancel-me")
    disable = endpoint.hold("disable-me")
    env = dict(HOME=str(out), PATH="/usr/bin:/bin", AETHERIA_STATE=str(state),
               AETHERIA_NODE=shutil.which("node"), AETHERIA_PYTHON=sys.executable,
               AETHERIA_DSH=str(ROOT / "m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js"),
               NATIVE_EXERCISE="dock-live", AETHERIA_ENABLE_SIDE_DOCK="1", AETHERIA_ENABLE_H_STAGE="1",
               AETHERIA_H_AVATAR=str(args.avatar.resolve()), AETHERIA_H_SCENE_ROOT=str(args.scene.resolve()))
    log = out / "native.log"
    with log.open("w") as stream:
        app = subprocess.Popen([args.binary.resolve(), "-avatarImage", slots / "perch.png",
                                "-expandedAvatarImage", slots / "rest.png", "-expressionDir", slots],
                               cwd=ROOT, env=env, stdout=stream, stderr=stream)

    async def marker(label, timeout=25):
        async with asyncio.timeout(timeout):
            while True:
                assert app.poll() is None, log
                for line in log.read_text().splitlines():
                    if line.startswith("PASS " + label):
                        print(line, flush=True)
                        return
                await asyncio.sleep(.08)

    try:
        await marker("credential_missing", 40)
        owner = await request(state, "owner")
        identity = {k: owner[k] for k in ("host_id", "owner_id")}
        info = await request(state, "service_status", **identity)
        assert info["adapter"] == "live" and info["state"] == "credential_missing"
        assert not endpoint.requests and not info["can_send"]
        draft["credential_ref"] = "AETHERIA_DOCK_FIXTURE_KEY"
        fields = dict(**identity, draft=draft, expected_revision=info["revision"])
        review = await request(state, "service_review", **fields, request_key="check")
        assert review["review"]["credential_available"]
        await request(state, "service_apply", **fields, request_key="enable", review_key="check")
        await marker("stripped prefix")
        release.set()
        await marker("gait stop")
        await marker("archive open")
        records = await history(state, scope)
        assert any(item["kind"] == "assistant" and item["content"] == "收到。明白啦" for item in records)
        char = dict(character_id=scope["character_id"])
        accepted = await request(state, "memory_review", **char, target_id=candidate,
                                 request_key="accept-schedule", change=dict(action="accept", expected_version=1))
        assert accepted["memory_id"]
        await marker("pulse")
        await marker("shortcut")
        await marker("disable in stream")
        cancel.set()
        records = await history(state, scope)
        operation = next(r["operation"] for r in records if r.get("content") == "cancel-me")
        assert (await request(state, "get", **scope, operation=operation))["turn_state"] == "cancelled"
        info = await request(state, "service_status", **identity)
        assert info["can_send"] and len(endpoint.requests) == 3
        revoked = next(r["operation"] for r in records if r.get("content") == "disable-me")
        await request(state, "service_disable", **identity, request_key="disable", expected_revision=info["revision"])
        assert not (await request(state, "service_status", **identity))["can_send"]
        disable.set()
        await marker("disabled refusal")
        assert (await request(state, "get", **scope, operation=revoked))["turn_state"] == "cancelled"
        assert not any(item["kind"] == "assistant" and item["operation"] in {revoked, operation}
                       for item in await history(state, scope))
        await marker("reading auto-close and bookmark restore", 35)
        await marker("early end")
        await marker("seated reading")
        await marker("page", 61)
        await marker("stretch", 35)
        await marker("return to stand")
        assert len(endpoint.requests) == 3 and not endpoint.discovery_requests
        assert all(body["model"] == "deepseek-flash" and body["stream"] for body in endpoint.requests)
        info = await request(state, "service_status", **identity)
        assert info["state"] == "disabled" and not info["can_send"]
        report = await request(state, "status")
        assert report["desktop"]["pool_peak"] <= 24 * 2**20
        await request(state, "stop")
        assert await asyncio.to_thread(app.wait, 15) == 0 and not (state / "host.sock").exists()
        for pid in (report["host_pid"], report["core_pid"]):
            with suppress(ProcessLookupError):
                os.kill(pid, 0)
                raise RuntimeError("residual process")
        print("PASS live loopback, 3 requests, disabled and clean exit")
    finally:
        release.set()
        if app.poll() is None:
            with suppress(Exception):
                await request(state, "stop")
                await asyncio.to_thread(app.wait, 10)
            if app.poll() is None:
                app.terminate()
                await asyncio.to_thread(app.wait, 10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "avatar", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--scene", required=True, type=Path)
    with provider() as server:
        asyncio.run(exercise(parser.parse_args(), server))
