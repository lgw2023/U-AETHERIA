"""Use actual QuickChat controls against a private A12 loopback grant."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
from threading import Event
from unittest.mock import patch

from aetheria_m0.conversation import RESET, RESET_PREVIEW
from aetheria_m0.store import Store
from context_preview_acceptance import basis, save
from history_search_acceptance import find_text, open_search, search_control
from history_window_acceptance import cash, nav, scope_fields
from history_window_fixture import record
from live_memory_acceptance import ask_live, read_bound_manifest
from live_persona_acceptance import native, persona_basis
from m0.tests.context_reset_integration import COMBINED_CATEGORIES, PERSONA, TEXTS, confirmation, seed
from m0.tests.provider import provider
from quick_chat import QuickChat
from quick_chat_acceptance import choose, control, inspect, ipc, open_chat
from workshop_acceptance import provenance


def preview(pet):
    control(pet, "reset")
    return inspect(pet, lambda r: "未发送草稿" in r["reset_preview"])


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    core = out/"core"
    core.mkdir()
    with closing(Store(core/"core.sqlite")) as store:
        scope, other = seed(store)
        number = store.conversations.get(scope)["number"]
        with store.db:
            for i in range(1000):
                record(store, scope, 1000, i)
    fields = scope_fields(scope)
    faults, calls = {}, []
    original = QuickChat.call
    entered, release = Event(), Event()

    def observe(bridge, method, body):
        if method == RESET_PREVIEW and faults.pop("unsupported", False):
            return {"error": "reset_unavailable"}
        result = original(bridge, method, body)
        if method == RESET:
            calls.append(dict(request=body, result=result))
            if faults.pop("lost", False):
                return {"error": "unavailable"}
            if faults.pop("late", False):
                entered.set()
                assert release.wait(12)
        return result

    rounds = []
    with provider() as endpoint, patch.object(QuickChat, "call", observe):
        endpoint.responder = lambda text, archive: "回信 " + text
        ui = out/"renderer"
        ui.mkdir()
        with native(opts, core, out, endpoint=endpoint, categories=COMBINED_CATEGORIES, renderer_state=ui) as pet:
            choose(pet, "上下文验收", f"会话 {number}")
            for i, text in enumerate(TEXTS):
                if i == 2:
                    before = cash(core)[:2], len(endpoint.requests)
                    draft = control(pet, "compose")["draft"]
                    assert draft == "你\n"
                    faults["unsupported"] = True
                    control(pet, "reset")
                    assert inspect(pet, lambda r: "升级本机 Core" in r["notice"])["draft"] == draft
                    preview(pet)
                    control(pet, "dismissReset")
                    assert not calls
                    preview(pet)
                    control(pet, "confirmReset")
                    empty = inspect(pet, lambda r: r["context_generation"] == 2 and "新上下文" in r["page_status"])
                    assert empty["history"] == "" and empty["draft"] == draft and empty["scope"] == fields
                    full = nav(pet, "older")
                    for _ in range(20):
                        if TEXTS[0] in full["history"]:
                            break
                        full = nav(pet, "older")
                    assert TEXTS[0] in full["history"]
                    old = nav(pet, "older")
                    assert max(old["focus"]) < min(full["focus"])
                    open_search(pet)
                    results, _ = find_text(pet, "旧聊天限定珊瑚")
                    hit = search_control(pet, "view")
                    back = search_control(pet, "back")
                    assert back["items"] == results["items"] and back["selected"] == results["selected"]
                    hit = search_control(pet, "view")
                    search_control(pet, "chat")
                    located = inspect(pet, lambda r: r["selected_text"] == "旧聊天限定珊瑚")
                    assert hit["target"]["operation"] == rounds[0]["operation"]
                    assert located["selected_turn"]["operation"] == rounds[0]["operation"]
                    assert basis(pet, rounds[0]["turn"], "周一") == rounds[0]["memory"]
                    assert persona_basis(pet, rounds[0]["turn"], PERSONA) == rounds[0]["persona"]
                    latest = nav(pet, "latest")
                    assert not latest["history"] and latest["draft"] == draft and (cash(core)[:2], len(endpoint.requests)) == before
                    save(out/"reading.json", dict(before=before, full=full["focus"], older=old["focus"],
                                                  target=hit["target"], draft=draft, history_increment=0))
                turn, result = ask_live(pet, core, fields, text)
                assert result["turn_state"] == "completed"
                manifest = read_bound_manifest(core, fields, turn)
                assert manifest["context_generation"] == 1 + i//2
                reqfile, = core.glob("live-runtime/*/witness/" + result["session"] + ".request.json")
                payload = json.loads(reqfile.read_bytes())
                assert payload == endpoint.requests[-1]
                doc = endpoint.archives[text]
                expected = [[{"role": "user", "text": TEXTS[i-1]}, {"role": "assistant", "text": "回信 "+TEXTS[i-1]}]] if i%2 else []
                assert [t["entries"] for t in doc["turns"]] == expected
                assert "周一" in doc["memory"][0]["content"] and doc["persona"][0]["value"] == PERSONA
                assert len(manifest["included_refs"].get("conversation", [])) == len(expected)
                rounds.append(dict(operation=turn["operation"], turn=turn, manifest=manifest, received=payload,
                                   memory=basis(pet, turn, "周一"), persona=persona_basis(pet, turn, PERSONA)))
            save(out/"rounds.json", rounds)
            control(pet, "input", text="待恢复草稿")
            preview(pet)
            ipc(core, "submit", **fields, operation="peer-input", text="另一客户端已受理")
            control(pet, "confirmReset")
            conflict = inspect(pet, lambda r: "重新预览" in r["notice"])
            assert conflict["context_generation"] == 2 and conflict["draft"] == "待恢复草稿"
            preview(pet)
            faults["lost"] = True
            control(pet, "confirmReset")
            inspect(pet, lambda r: "待核对" in r["notice"] and r["context_generation"] == 3)
            control(pet, "close")
            open_chat(pet)
            prepared = ipc(core, RESET_PREVIEW, **scope._asdict())
            ipc(core, RESET, **confirmation(prepared, "later-peer-reset"))
            inspect(pet, lambda r: r["context_generation"] == 4)
            control(pet, "reset")
            restored = inspect(pet, lambda r: r["context_generation"] == 4 and r["reset_title"] == "重新开始上下文…")
            assert calls[-1]["request"] == calls[-2]["request"]
            assert calls[-1]["result"]["receipt"]["context_generation"] == 3 and restored["draft"] == "待恢复草稿"
            control(pet, "conversation", id=other.conversation_id)
            preview(pet)
            faults["late"] = True
            control(pet, "confirmReset")
            try:
                assert entered.wait(5)
                control(pet, "bind")
            finally:
                release.set()
            switched = inspect(pet, lambda r: r["scope"] == scope_fields(other) and r["send_enabled"])
            assert switched["draft"] == "" and switched["context_generation"] == 1
            choose(pet, "上下文验收", f"会话 {number}")
            back = inspect(pet, lambda r: r["context_generation"] == 5)
            assert back["draft"] == "待恢复草稿"
            control(pet, "reset")
            inspected = inspect(pet, lambda r: r["reset_title"] == "重新开始上下文…" and r["context_generation"] == 5)
            assert calls[-1]["request"] == calls[-2]["request"] and inspected["draft"] == "待恢复草稿"
            preview(pet)
            faults["lost"] = True
            control(pet, "confirmReset")
            inspect(pet, lambda r: "待核对" in r["notice"] and r["context_generation"] == 6)
            old_pid = ipc(core, "status")["core_pid"]
            accepted = calls[-1]
        restart = out/"relaunch"
        restart.mkdir()
        with native(opts, core, restart, endpoint=endpoint, categories=COMBINED_CATEGORIES, renderer_state=ui) as pet:
            initial = inspect(pet, lambda r: r["context_generation"] == 6 and r["reset_title"] == "恢复上下文重置")
            assert initial["draft"] == "待恢复草稿" and ipc(core, "status")["core_pid"] != old_pid
            control(pet, "reset")
            recovered = inspect(pet, lambda r: r["reset_title"] == "重新开始上下文…" and r["context_generation"] == 6)
            assert calls[-1] == accepted and recovered["draft"] == "待恢复草稿"
            save(out/"recovery.json", dict(calls=calls, restored=restored, switched=switched, final=inspected,
                                           restarted=recovered))
    save(out/"summary.json", dict(provenance(), status="passed", generations=[1,1,2,2], latest=6,
                                  loopback_http=len(endpoint.requests), admissions=cash(core)[1], external=0))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    opts = cli.parse_args()
    opts.mode = "functional"
    run(opts)
