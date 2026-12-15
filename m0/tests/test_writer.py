import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from aetheria_m0.local_speech import Job, Writer


class Framing(IsolatedAsyncioTestCase):
    async def test_restart_partial_late_idle_and_contamination(self):
        with TemporaryDirectory() as d:
            path = Path(d)/"producer"
            path.write_text("""#!/usr/bin/python3
import struct, sys, time
r, w = sys.stdin.buffer, sys.stdout.buffer
while key := r.read(16):
    text = r.read(int.from_bytes(r.read(4),'little'))
    if text == b'crash':
        sys.exit(3)
    if text == b'partial':
        w.write(key)
        break
    if text == b'late':
        key = bytes(16)
    if text == b'cancel':
        time.sleep(.4)
    w.write(key+struct.pack('<II',22050,2500)+text[:1]*5000+key+struct.pack('<II',22050,0))
    w.flush()
""")
            path.chmod(0o700)
            pool = Writer()
            pool.idle = .25

            async def run(text):
                job = Job(str(path), text, ('scope',text), pool)
                if text == "cancel":
                    while not job.process:
                        await asyncio.sleep(.001)
                    job.cancel()
                await job.task
                if len(text) > 1:
                    self.assertIsNone(job.data)
                    self.assertIsNone(pool.child)
                else:
                    self.assertEqual(job.data[44:], text.encode()*5000)
                return job

            for fault in ('crash', 'partial', 'late', 'cancel'):
                await run(fault)
                a = await run('a')
                b = await run('b')
                self.assertIs(a.process, b.process)
                self.assertNotEqual(a.digest, b.digest)
            await asyncio.sleep(.35)
            self.assertIsNone(pool.child)
            await pool.reaping
            self.assertIsNotNone(b.process.returncode)
            c = await run('c')
            self.assertIsNot(c.process, b.process)
            pool.close()
            await pool.reaping

    async def test_silent_start_and_epoch(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "ready"
            path.write_text("""#!/usr/bin/python3
import sys
sys.stdout.buffer.write(b'RD36')
sys.stdout.flush()
if sys.stdin.buffer.read(1):
    sys.exit(9)
""")
            path.chmod(0o700)
            pool = Writer()
            pool.prepare(str(path))
            task = pool.preparing
            pool.prepare(str(path))
            self.assertIs(task, pool.preparing)
            await task
            self.assertLess(pool.stats["created"], pool.stats["ready"])
            p = pool.child
            await asyncio.sleep(.05)
            self.assertIsNone(p.returncode)
            pool.close()
            await pool.reaping
            pool.prepare(str(path))
            await asyncio.sleep(0)
            pool.close()
            await pool.preparing
            if pool.reaping:
                await pool.reaping
            self.assertIsNone(pool.child)
