"""Select an A19 message in AppKit, reject it, then kill and reopen a real extraction renderer."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
from unittest.mock import patch

from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.store import Store
from assisted_memory_acceptance import CASES, reply
from context_preview_acceptance import save
from history_search_acceptance import find_text, open_search, search_control
from local_app_acceptance import opened, run_pet, until
from memory_acceptance import act, memory, settled
from m0.tests.integration import gone, ready
from m0.tests.live_integration import configure
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import complete, new_conversation
from quick_chat_acceptance import control, inspect, ipc, open_chat
from workshop_acceptance import owned_host, parser


def locate(pet, needle, operation):
    open_search(pet)
    page, _ = find_text(pet, needle)
    assert len(page["items"]) == 1, page
    target = search_control(pet, "view")["target"]
    assert target["operation"] == operation
    search_control(pet, "chat")
    inspect(pet, lambda row: (row["selected_turn"] or {}).get("operation") == operation and row["selected_text"] == needle)
    return target


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    core, ui = out / "core", out / "app"
    core.mkdir()
    ui.mkdir()
    quotes = [row[0] for row in CASES[:2]]
    with closing(Store(core / "core.sqlite")) as store:
        _, scope = new_conversation(store, "原生恢复合成角色")
        for index, quote in enumerate(quotes):
            complete(store, scope, f"old-{index}", "上次谈过。" + quote, "合成答复")
    args = parser().parse_args(["--state",str(out),"--core-state",str(core),"--start-host","live"])
    args.dsh, args.node = opts.dsh, shutil.which("node")
    with provider() as endpoint:
        route = configure(core, endpoint, categories=MEMORY_CATEGORIES)
        endpoint.responder = reply
        with patch.dict(os.environ, {route["credential_ref"]:endpoint.key}), owned_host(args):
            asyncio.run(ready(core))
            with opened(opts.app, ui) as connection:
                pet = run_pet(connection, core, "attach")
                open_chat(pet)
                control(pet, "character", id=scope.character_id)
                inspect(pet, lambda row: row["character_id"] == scope.character_id and not row["busy"])
                target = locate(pet, "不加糖", "old-0")
                act(pet, "open")
                assert act(pet, "assist")["evidence"] == "上次谈过。" + quotes[0]
                memory(pet, "select_text", text=quotes[0])
                act(pet, "preview")
                act(pet, "authorize")
                assert not endpoint.requests
                act(pet, "confirm")
                settled(pet, lambda row: row["target"] and quotes[0] in row["evidence"] and "preference.drink" in row["evidence"])
                memory(pet, "draft", text="我偏爱无糖拿铁")
                assert "待审" in act(pet, "save")["notice"]
                assert "已拒绝" in act(pet, "reject")["notice"]
                assert "preference.drink" not in act(pet, "assist")["evidence"]
                memory(pet, "close")
                search_control(pet, "back")
                target2 = locate(pet, "短篇", "old-1")
                act(pet, "open")
                assert act(pet, "assist")["evidence"] == "上次谈过。" + quotes[1]
                memory(pet, "select_text", text=quotes[1])
                act(pet, "preview")
                gate = endpoint.hold(quotes[1], before_text=True)
                try:
                    act(pet, "confirm")
                    until(lambda: len(endpoint.requests), lambda n: n == 2)
                    renderer = pet.process.pid
                    os.kill(renderer, signal.SIGKILL)
                    asyncio.run(gone(renderer))
                    def original():
                        with closing(sqlite3.connect(core/"core.sqlite")) as db:
                            db.row_factory = sqlite3.Row
                            return dict(db.execute("SELECT * FROM extraction_attempts ORDER BY rowid DESC LIMIT 1").fetchone())
                    stopped = until(original, lambda row: row["status"] != "admitted")
                    assert stopped["status"] in {"surface_lost","cancelled"} and stopped["sent_at"]
                finally:
                    gate.set()
            with opened(opts.app, ui) as connection:
                pet = run_pet(connection, core, "attach")
                assert pet.process.pid != renderer
                open_chat(pet)
                inspect(pet, lambda row: (row["scope"] or {}).get("conversation_id") == scope.conversation_id)
                act(pet, "open")
                restored = act(pet,"restore")["notice"]
                assert stopped["status"] in restored
                assert len(endpoint.requests) == 2 and endpoint.discovery_requests == 0
            with closing(sqlite3.connect(core/"core.sqlite")) as db:
                assert db.execute("SELECT status FROM memory_candidates").fetchall() == [("rejected",)]
                assert db.execute("SELECT count(*) FROM extraction_attempts").fetchone()[0] == 2
            save(out/"summary.json",dict(old_source=target, interrupted_source=target2, killed_renderer=renderer,
                 restored_renderer=pet.process.pid, status=restored, attempt=stopped["attempt_id"], posts=2,
                 reviewed="owner_edit_then_reject", discovery=0, real_provider_http=0))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for field in ("dsh","app","output"):
        cli.add_argument("--"+field, type=Path, required=True)
    run(cli.parse_args())
