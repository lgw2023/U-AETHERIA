import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0 import dev_metal


class PreviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / "config.json"
        self.binary = self.root / "preview"
        self.binary.write_text("#!/bin/sh\nexit 8\n")
        self.binary.chmod(0o700)
        self.package = self.root / "checked.avatar"
        self.package.write_bytes(b"fixture")
        self.shader = self.root / "Audit.metal"
        self.shader.write_bytes(b"shader")
        self.pin()

    def pin(self):
        files = dict(binary=self.binary, shader=self.shader, package=self.package)
        digests = {k: sha256(p.read_bytes()).hexdigest() for k, p in files.items()}
        self.config.write_text(json.dumps(dict(binary=str(self.binary), package=str(self.package), sha256=digests)))
        self.config.chmod(0o600)

    def test_development_only(self):
        for module, expected in (("aetheria_m0", 2), ("aetheria_m0.dev", 0)):
            result = subprocess.run([sys.executable, "-B", "-m", module, "--state", self.root,
                                     "start", "--adapter", "mock", "--metal-preview", self.config,
                                     *(["--help"] if expected == 0 else [])], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, expected)
            self.assertIn(b"--metal-preview", result.stdout + result.stderr)
        subprocess.run([sys.executable, "-B", "-c",
                        "import sys, aetheria_m0.core; assert 'aetheria_m0.dev_metal' not in sys.modules"],
                       check=True)

    async def test_private_pinned_files(self):
        self.assertEqual(dev_metal.load_config(self.config), (self.binary, self.package))
        self.config.chmod(0o644)
        with self.assertRaises(ValueError):
            dev_metal.load_config(self.config)
        self.config.chmod(0o600)
        for file in (self.binary, self.package, self.shader):
            file.write_bytes(b"changed")
            with patch.object(dev_metal, "adapter") as loader, patch.object(dev_metal, "diagnostic") as log:
                await dev_metal.supervise(None, self.config)
                log.assert_called_once_with("metal_preview_unavailable")
                loader.assert_not_called()
            self.pin()

    async def test_no_binding_no_child(self):
        core = SimpleNamespace(proactive=SimpleNamespace(presence=None))
        with patch.object(dev_metal, "adapter") as loader:
            task = asyncio.create_task(dev_metal.supervise(core, self.config))
            await asyncio.sleep(.1)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            loader.return_value.follow.assert_not_called()

    async def test_explicit_host_owns_one_isolated_child(self):
        from aetheria_m0.__main__ import request
        from aetheria_m0.store import Store
        from aetheria_m0.wire import ProtocolError
        from m0.tests.test_identity_conversation import new_conversation

        store = Store(self.root / "core.sqlite")
        try:
            _, scope = new_conversation(store)
        finally:
            store.close()
        # Capture field names only. A credential sentinel must never reach this environment.
        self.binary.write_text(f"#!{sys.executable}\n" + """
import json, os, sys
from pathlib import Path
assert 'AETHERIA_SENTINEL_KEY' not in os.environ
assert set(json.loads(sys.argv[2])) == {'core_epoch','presentation_generation'}
with Path(sys.argv[1]).with_suffix('.seen').open('a') as log:
    print(os.getpid(), file=log, flush=True)
    def reply(): print(json.dumps(dict(pid=os.getpid(),ready=True,visible=True,accepted=True)),flush=True)
    reply()
    for line in sys.stdin:
        packet = json.loads(line)
        if packet:
            print(' '.join(sorted(packet)),file=log,flush=True)
        reply()
""")
        self.pin()
        seen = self.package.with_suffix(".seen")
        host = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-m", "aetheria_m0.dev", "--state", self.root,
            "start", "--adapter", "mock", "--metal-preview", self.config,
            env={**os.environ, "AETHERIA_SENTINEL_KEY": "fixture"})
        try:
            async with asyncio.timeout(12):
                while not (self.root / "host.sock").exists():
                    await asyncio.sleep(.05)
                fields = dict(character_id=scope.character_id, conversation_id=scope.conversation_id)
                while True:
                    try:
                        await request(self.root, "proactive_presence", surface_id="pet", available=False, **fields)
                        break
                    except (OSError, ProtocolError):
                        await asyncio.sleep(.05)
                await request(self.root, "submit", operation="preview-op", text="private text", **fields)
                while not seen.exists() or len(seen.read_text().splitlines()) < 2:
                    await asyncio.sleep(.05)
                pid, *rows = seen.read_text().splitlines()
                self.assertEqual(set(rows), {"command_id core_epoch expires_at invite phase presentation_generation sequence style"})
                await request(self.root, "stop")
                self.assertEqual(await host.wait(), 0)
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(pid), 0)
        finally:
            if host.returncode is None:
                host.terminate()
                await host.wait()
