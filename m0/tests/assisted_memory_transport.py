"""Verify the extraction-purpose preloaded fetch boundary without a live provider."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.assisted_claim import INSTRUCTION
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import new_id
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.provider import Handler, provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


async def check(root,endpoint,mode):
    cfg=configure(root,endpoint)
    with patch.dict(os.environ,{cfg["credential_ref"]:endpoint.key}),closing(Store(root/"core.sqlite")) as store:
        core=Core(SimpleNamespace(state=root,adapter="live"),store)
        core.runtime_state="ready"
        _,scope=new_conversation(store)
        text="我吃晚餐时偏爱清淡口味。"
        sid=source(store,scope,new_id(),text)
        key=new_id()
        def command(method,**fields):
            return core.assisted.command(scope,"assisted_"+method,{**scope._asdict(),**fields},valid_id)
        selection=dict(source_event_id=sid,start=0,end=len(text),renderer_pid=os.getpid(),request_key=key)
        command("authorize",review=command("preview",**selection)["review"],max_calls=1)
        preview=command("preview",**selection)
        # Own the DSH boundary in the probe. Core still performs real admission/quota accounting.
        with patch.object(core.assisted,"run",return_value=None):
            pending=command("confirm",**selection,preview=preview["preview"])
            await core.assisted.task
        env=dict(os.environ,AETHERIA_LIVE_CONFIG=str(root/"live-route.json"),AETHERIA_LIVE_GRANT=core.live.grant,
                 AETHERIA_LIVE_MODEL=cfg["model"],AETHERIA_LIVE_REVISION=core.live.revision,
                 AETHERIA_LIVE_TOKENS=str(preview["max_tokens"]),AETHERIA_LIVE_REF=cfg["credential_ref"],
                 AETHERIA_CONTEXT_DATABASE=str(root/"core.sqlite"),AETHERIA_SPIKE_SESSION=pending["attempt_id"],
                 AETHERIA_EXTRACTION_REQUEST=key,AETHERIA_EXTRACTION_PARENT=str(os.getpid()),DEEPSEEK_BASE_URL=cfg["endpoint"])
        posts=[]
        original=Handler.do_POST
        def serve(handler):
            posts.append(handler.path)
            if mode!="redirect":
                return original(handler)
            handler.send_response(307)
            handler.send_header("Location",cfg["endpoint"]+"/second")
            handler.end_headers()
        with patch.object(Handler,"do_POST",serve):
            probe=await asyncio.create_subprocess_exec(shutil.which("node"),"--experimental-sqlite",
                Path(__file__).with_name("proactive_transport_probe.mjs"),mode,INSTRUCTION,text,env=env)
            assert await asyncio.wait_for(probe.wait(),8)==0,mode
        assert posts==(["/v1/messages"] if mode in ("once","redirect") else []) and not endpoint.discovery_requests
        return dict(mode=mode,posts=posts,admissions=1)


async def main(output):
    with provider() as endpoint,output.open("x") as stream:
        for mode in ("once","address","model","tokens","key","key_binding","revision","tool","source",
                     "extra_message","extra_block","input","expired","fence","attempt","redirect"):
            with tempfile.TemporaryDirectory() as folder:
                print(json.dumps(await check(Path(folder),endpoint,mode)),file=stream,flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output",type=Path,required=True)
    asyncio.run(main(cli.parse_args().output))
