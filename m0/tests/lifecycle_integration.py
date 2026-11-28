"""Reconcile the original DSH terminal after losing the archive receipt and Core."""
import argparse
import asyncio
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.__main__ import request
from aetheria_m0.live import COMBINED_CATEGORIES, read_route
from m0.tests.cognitive_integration import cold_forget
from m0.tests.identity_integration import create
from m0.tests.integration import ready
from m0.tests.live_integration import configure, host
from m0.tests.provider import provider
from m0.tests.social_integration import review_fault_environment


async def exercise(root, dsh, endpoint):
    cfg = configure(root, endpoint, categories=COMBINED_CATEGORIES)
    endpoint.key = "a13-loopback"
    endpoint.responder = lambda text, archive: "旧回合 迟到终态"
    env = review_fault_environment(root/"fault", "character_archive_receipted", "archive")
    env[cfg["credential_ref"]] = endpoint.key
    with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}), host(root, dsh, env):
        await ready(root)
        card, scope = await create(root, "冷对账")
        body = dict(owner_id=card["owner_id"], character_id=card["character_id"])
        cfg = SimpleNamespace(node=Path(shutil.which("node")), dsh=dsh, live=read_route(root))
        async def archive():
            return await request(root, "character_archive_receipted", **body, expected_version=1, request_key="archive")
        chain = await cold_forget(root,endpoint,cfg,scope,archive,expected_reply="旧回合 迟到终态",
                                  invalidation="permission_version_changed")
        restored = await request(root, "character_restore_receipted", **body, expected_version=2, request_key="restore")
        assert restored["permission_version"] == 3 and len(endpoint.requests) == 1
        print(f"PASS terminal={chain}, DSH and HTTP original request count=1, restore generation=3")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh",type=Path,required=True)
    cli.add_argument("--state",type=Path,help="Retain the synthetic database and DSH witness in a new directory")
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="a13-cold-",dir="/tmp") as tmp, provider() as endpoint:
        root = args.state or Path(tmp)
        if args.state:
            os.umask(0o077)
            root.mkdir(mode=0o700)
        asyncio.run(exercise(root, args.dsh.resolve(), endpoint))
