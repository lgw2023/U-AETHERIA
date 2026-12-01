"""Verify exact Messages transport permissions, including a real loopback redirect."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.core import Core
from aetheria_m0.identity import now_ms
from aetheria_m0.proactive_generation import INSTRUCTION
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.provider import Handler, provider
from m0.tests.test_identity_conversation import new_conversation


def run(root, endpoint, mode):
    cfg = configure(root,endpoint)
    with patch.dict(os.environ,{cfg["credential_ref"]:endpoint.key}), closing(Store(root/"core.sqlite")) as store:
        core = Core(SimpleNamespace(adapter="live",state=root),store)
        core.runtime_state = "ready"
        _, scope = new_conversation(store)
        policy = core.proactive
        status = policy.status(scope)
        policy.configure(scope,dict(request_key="enable",expected_version=1,change=dict(
            stamp=status["stamp"],enabled=True,frequency="hourly",quiet_start=None,quiet_end=None,content_mode="model",
            authorization=dict(review=status["model"]["review"],max_calls=1,fields=[]))))
        policy.delivery("proactive_presence",scope,dict(available=True,surface_id="local"))
        with store.db:
            policy.schedule(policy.presence,policy.settings(scope),now_ms(),now_ms(),None)
            store.db.execute("UPDATE proactive_attempts SET generation='generating'")
        event = policy.open_event()
        text, attempt, _ = core.generation_driver.current(event)
        spec = core.live
        env = dict(os.environ,AETHERIA_LIVE_CONFIG=str(root/"live-route.json"),AETHERIA_LIVE_GRANT=spec.grant,
                   AETHERIA_LIVE_MODEL=cfg["model"],AETHERIA_LIVE_REVISION=spec.revision,
                   AETHERIA_LIVE_TOKENS=str(cfg["max_output_tokens"]),AETHERIA_LIVE_REF=cfg["credential_ref"],
                   AETHERIA_CONTEXT_DATABASE=str(root/"core.sqlite"),AETHERIA_SPIKE_SESSION=attempt["attempt_id"],
                   AETHERIA_PROACTIVE_EVENT=event["event_id"],AETHERIA_PROACTIVE_PARENT=str(os.getpid()),
                   DEEPSEEK_BASE_URL=cfg["endpoint"])
        posts = []
        original = Handler.do_POST
        def serve(handler):
            posts.append(handler.path)
            if mode != "redirect":
                return original(handler)
            handler.send_response(307)
            handler.send_header("Location",cfg["endpoint"]+"/redirect-destination")
            handler.end_headers()
        with patch.object(Handler,"do_POST",serve):
            subprocess.run([shutil.which("node"),"--experimental-sqlite",Path(__file__).with_name("proactive_transport_probe.mjs"),
                            mode,INSTRUCTION,text],check=True,env=env,timeout=8)
        assert posts == (["/v1/messages"] if mode in ("once","redirect") else []), (mode,posts)
        return dict(mode=mode,requests=posts)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output",required=True,type=Path)
    args = cli.parse_args()
    with provider() as endpoint, args.output.open("x") as stream:
        for mode in ("once","address","model","tokens","key","key_binding","revision","tool","source",
                     "extra_message","extra_block","input","expired","fence","attempt","redirect"):
            with tempfile.TemporaryDirectory() as tmp:
                print(json.dumps(run(Path(tmp).resolve(),endpoint,mode)),file=stream,flush=True)
