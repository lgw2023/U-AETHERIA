"""Explicit parallel preview for an A-side AvatarProjection. No IPC or default registration."""
import asyncio
import json
import os


async def follow(projection, binary, package, observe=None):
    """Own one projection and child for the session. Caller cancels on switch or stop."""
    child = None
    receipt = getattr(projection, "receipt", None)
    try:
        env = {k: os.environ[k] for k in ('HOME', 'PATH', 'USER', 'TMPDIR') if k in os.environ}
        if token := getattr(projection, 'desktop', None):
            env['AETHERIA_DEV_METAL_DESKTOP'] = token
        launch = asyncio.create_task(asyncio.create_subprocess_exec(
            binary, package, json.dumps(projection.binding),
            env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL))
        try:
            child = await asyncio.shield(launch)
        except asyncio.CancelledError:
            # Shutdown may race with subprocess creation. Always collect its handle.
            child = await launch
            raise

        async def receive():
            line = await asyncio.wait_for(child.stdout.readline(), 12)
            if not line:
                if await asyncio.wait_for(child.wait(), 2):
                    raise RuntimeError('Metal preview failed')
                return None
            status = json.loads(line)
            if status['pid'] != child.pid or not status['ready']:
                raise RuntimeError('Invalid preview state')
            if observe:
                observe(status)
            return status

        state = await receive()
        while state and child.returncode is None:
            packet = await projection.snapshot()
            if receipt:
                receipt.sending(packet)
            child.stdin.write(json.dumps(packet, allow_nan=False).encode() + b'\n')
            await child.stdin.drain()
            state = await receive()
            if state and packet and state['visible'] and not state['accepted']:
                raise RuntimeError('Metal preview rejected a snapshot')
            if receipt and state:
                receipt.observe(packet, state)
            await asyncio.sleep(.04 if receipt and receipt.pending else .25)
        if child.returncode:
            raise RuntimeError('Metal preview failed')
    finally:
        if receipt:
            receipt.invalidate()
        try:
            if child:
                child.stdin.close()
                try:
                    await asyncio.wait_for(child.wait(), 3)
                except asyncio.TimeoutError:
                    child.kill()
                    await child.wait()
        finally:
            await projection.retire()
