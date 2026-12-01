"""Drive a real restricted Host/Core with silent, blocked and restarted pipe fixtures."""
import asyncio
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from uuid import uuid4

from aetheria_m0.__main__ import parser, request
from aetheria_m0.host import Host
from aetheria_m0.wire import ProtocolError
from m0.tests.identity_integration import create
from m0.tests.integration import eventually


class HostBoundaryTests(IsolatedAsyncioTestCase):
    async def test_dead_helper_and_silent_surface_release_ownership(self):
        with TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            args = ["--adapter","mock","--idle-helper",sys.executable]
            host = Host(parser().parse_args(["--state",tmp,"start",*args]),args)
            children = []
            async def spawn(name):
                self.assertEqual(name, "Provider")
                source = """import json,sys,time
c=json.loads(sys.stdin.readline())["payload"]
assert c["idle_only"] and c["observation_types"] == ["idle_state"] and not c["check_app"]
if sys.argv[1] != "1":
    print(json.dumps(dict(state="active", observed_at=time.time_ns()//1000000, payload=dict(state="active"))),flush=True)
sys.stdin.buffer.read()
"""
                child = await asyncio.create_subprocess_exec(sys.executable,"-Bc",source,str(len(children)),
                    stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE)
                children.append(child)
                return child
            host.perception.spawn = spawn
            task = asyncio.create_task(host.run())
            def status():
                return request(root,"status")
            try:
                initial = await eventually(status,lambda r:r.get("runtime") == "ready","startup")
                self.assertFalse(initial["perception_helper_pids"])
                for method in ("_perception_status","_perception_sample","perception_settings"):
                    with self.assertRaisesRegex(ProtocolError,"invalid_request"):
                        await request(root,method)
                _, scope = await create(root,"restricted host")
                target = dict(scope,owner_id=(await request(root,"owner"))["owner_id"])
                async def configure(change):
                    s = await request(root,"proactive_status",**target)
                    return await request(root,"proactive_configure",**target,request_key=uuid4().hex,
                           expected_version=s["settings"]["version"],change=dict(change,stamp=s["stamp"]))
                await configure(dict(enabled=True,frequency="hourly",quiet_start=None,quiet_end=None))
                ctx = (await request(root,"proactive_status",**target))["context"]
                await configure(dict(context_action="grant",hours=1,installation_id=ctx["installation_id"],
                                     capture_version=ctx["capture_version"]))
                self.assertFalse(children)
                async def pulse():
                    return await request(root,"proactive_presence",**scope,surface_id="native",available=True)
                await pulse()
                ready = await eventually(status,lambda r:r["idle_metrics"]["samples"] == 1,"first sample")
                self.assertEqual(ready["perception_helper_pids"],{"idle_state":children[0].pid})
                children[0].kill()
                lost = await eventually(status,lambda r:len(children)==2 and not r["idle_metrics"]["cached"],"restarted")
                self.assertEqual(lost["idle_metrics"]["markers"],0)
                # The second Helper is deliberately silent. A dead surface sends no retirement message.
                await eventually(status,lambda r:not r["perception_helper_pids"],"lease expiry",timeout=14)
                self.assertIsNotNone(children[1].returncode)
                await pulse()
                await eventually(status,lambda r:r["idle_metrics"]["samples"] == 2,"reconnected")
                self.assertEqual((await pulse())["context_state"],"active")
                await request(root,"proactive_retire",**scope,surface_id="native")
                final = await status()
                self.assertFalse(final["perception_helper_pids"])
                self.assertEqual(final["idle_metrics"]["cached"],0)
            finally:
                host.stopping.set()
                await asyncio.wait_for(task,16)
            self.assertFalse((root/"host.sock").exists())
            self.assertIsNone(host.perception.deadline)
            self.assertTrue(all(c.returncode is not None for c in children))
