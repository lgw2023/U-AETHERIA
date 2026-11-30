"""Drive the A19 results and preview through actual AppKit controls."""
from time import monotonic

from conversation_manager_acceptance import manage
from history_window_acceptance import cash, save
from quick_chat_acceptance import control, inspect


def search_control(pet, action=None, **fields):
    def probe(name):
        return control(pet, "conversation_manager", conversation_manager="inspect",
                       search_action=name or "inspect", **fields)["conversation_manager"]["search"]
    result = probe(action)
    deadline = monotonic() + 12
    while result["busy"]:
        assert monotonic() < deadline, result
        result = probe("inspect")
    return result


def open_search(pet):
    manage(pet, "open")
    first = manage(pet, "search")["search"]
    assert first["visible"] and manage(pet, "search")["search"]["windows"] == first["windows"]


def first_search(pet, core, endpoint, out):
    assert not control(pet, "inspect")["scope"]
    before = cash(core), len(endpoint.requests)
    open_search(pet)
    search_control(pet, "input", text="　 ")
    empty = search_control(pet, "search")
    assert "请输入" in empty["status"] and empty["searches"] == 0
    needle = "👩🏽‍💻 é"
    assert search_control(pet, "compose", text=needle)["searches"] == 0
    page = search_control(pet, "search")
    assert len(page["items"]) == 20 and page["more"], page
    page = search_control(pet, "select", index=18)
    original = search_control(pet, "view")
    assert original["target"]["message_id"] == page["items"][18] and original["highlight"] == needle, original
    for way in ("older", "newer"):
        assert search_control(pet, way)["preview"]
    back = search_control(pet, "back")
    for key in ("query", "selected", "scroll", "items", "searches"):
        assert back[key] == page[key], key
    assert not control(pet, "inspect")["scope"] and before == (cash(core), len(endpoint.requests))
    save(out / "unbound.json", dict(before=before, after=back, original=original))


def find_text(pet, text):
    search_control(pet, "input", text=text)
    result = search_control(pet, "search")
    empty_pages = 0
    while not result["items"] and result["more"]:
        empty_pages += 1
        assert "可继续查找" in result["status"]
        result = search_control(pet, "more")
    return result, empty_pages


def run(opts):
    from collections import Counter
    from contextlib import closing
    import os
    from threading import Event
    from unittest.mock import patch

    from aetheria_m0.store import Store
    from history_window_acceptance import scope_fields
    from history_window_fixture import record
    from live_persona_acceptance import native
    from memory_acceptance import act, memory
    from m0.tests.provider import provider
    from m0.tests.test_identity_conversation import new_conversation, complete
    from quick_chat import QuickChat
    from quick_chat_acceptance import held_turn, ipc
    from workshop_follow_acceptance import visual

    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    core = out / "core"
    core.mkdir()
    with closing(Store(core / "core.sqlite")) as store:
        _, a = new_conversation(store)
        def another():
            return store.conversations.scope(a.character_id, store.conversations.create(a.character_id)["conversation_id"])
        b, archived = another(), another()
        complete(store, b, "old-turn", "我喜欢咖啡", "保留的原文")
        complete(store, b, "long-turn", "省略" + "z" * (140 * 1024), "结束")
        complete(store, archived, "archived-turn", "归档消息", "保留的原文")
        with store.db:
            store.record("old-turn", "tool", "tool_result", "core", content="暂存标记")
            for i in range(1000):
                record(store, a if i % 2 else b, 1000, i)
            store.db.execute("UPDATE conversations SET title='同名'")
        store.conversations.set_state(archived, "archived", store.withdraw_queued)
        source = store.db.execute("SELECT source_event_id FROM experience_sources WHERE operation='old-turn' ORDER BY history_seq").fetchone()[0]
    calls = Counter()
    bind_generations = []
    history_call = QuickChat.call
    entered, release = Event(), Event()
    faults = {}

    def tracked(chat, method, body):
        calls[method] += 1
        result = history_call(chat, method, body)
        if method == "chat_bind":
            bind_generations.append(chat.generation)
        if method == "conversation_search":
            if faults.pop("unavailable", False):
                return {"error":"search_unavailable"}
            if faults.pop("delay", False):
                entered.set()
                assert release.wait(12)
        return result

    with provider() as endpoint, patch.object(QuickChat, "call", tracked):
        with native(opts, core, out, synthetic=True, endpoint=endpoint) as pet:
            control(pet, "character", id=a.character_id)
            inspect(pet, lambda r: not r["busy"] and r["character_id"] == a.character_id)
            first_search(pet, core, endpoint, out)
            # Other controls share the manager but own separate selection/draft state.
            manage(pet, "select", id=b.conversation_id)
            manager = manage(pet, "title", title="管理窗未存标题")
            assert manager["title"] == "管理窗未存标题"
            search_control(pet, "scope", index=1)
            search_control(pet, "speaker", index=2)
            assert not find_text(pet, "咖啡")[0]["items"]
            search_control(pet, "speaker", index=1)
            assert find_text(pet, "咖啡")[0]["items"]
            assert manage(pet)["title"] == manager["title"]
            search_control(pet, "scope", index=0)
            search_control(pet, "speaker", index=0)
            control(pet, "conversation", id=a.conversation_id)
            control(pet, "bind")
            inspect(pet, lambda r: r["scope"] == scope_fields(a) and r["send_enabled"])
            endpoint.responder = lambda text, archive: "暂存标记 结束"
            op, gate = held_turn(pet, endpoint, "正在生成的 A")
            try:
                image, receipt = visual(pet, op, "speaking")
                inspect(pet, lambda r: "暂存标记" in r["history"])
                control(pet, "input", text="A 的未发送草稿 暂存标记")
                before = cash(core), len(endpoint.requests), calls["chat_bind"]
                assert not find_text(pet, "暂存标记")[0]["items"]
                result, empty_pages = find_text(pet, "咖啡")
                assert empty_pages and result["items"]
                located = search_control(pet, "view")
                assert located["highlight"] == "咖啡" and located["target"]["operation"] == "old-turn"
                back = search_control(pet, "back")
                active = control(pet, "inspect")
                assert active["scope"] == scope_fields(a) and active["cancel_enabled"] and active["operation"] == op
                assert active["draft"] == "A 的未发送草稿 暂存标记" and back["selected"] == result["selected"]
                assert before == (cash(core), len(endpoint.requests), calls["chat_bind"])
                assert pet.window()["image_digest"] == image["digest"] and image["command_id"] == receipt["command_id"]
                control(pet, "cancel")
                inspect(pet, lambda r: not r["operation"])
            finally:
                gate.set()
            search_control(pet, "view")
            search_control(pet, "chat")
            jumped = inspect(pet, lambda r: r["scope"] == scope_fields(b) and r["selected_text"] == "咖啡")
            assert jumped["selected_turn"]["operation"] == "old-turn" and bind_generations == [1,2], bind_generations
            search_control(pet, "chat")
            same = inspect(pet, lambda r: r["page_reads"] > jumped["page_reads"] and r["selected_text"] == "咖啡")
            assert bind_generations == [1,2] and same["source_pins"] == 1
            control(pet, "persona_basis")
            basis = inspect(pet, lambda r: "本回合" in r["basis"])
            assert basis["selected_turn"] == jumped["selected_turn"]
            act(pet, "open")
            extracted = act(pet, "extract")
            assert source in extracted["evidence"], extracted
            act(pet, "accept")
            act(pet, "active")
            assert "停止使用" in act(pet, "forget")["notice"]
            memory(pet, "close")
            search_control(pet, "back")
            assert control(pet, "inspect")["scope"] == scope_fields(b)
            assert find_text(pet, "咖啡")[0]["items"]
            assert search_control(pet, "view")["target"] == located["target"]
            search_control(pet, "back")
            act(pet, "open")
            assert "来源已失效" in act(pet, "extract")["notice"]
            memory(pet, "close")
            assert find_text(pet, "省略")[0]["items"]
            omitted = search_control(pet, "view")
            assert omitted["target"]["operation"] == "long-turn" and "已省略" in omitted["text"] and not omitted["highlight"]
            search_control(pet, "chat")
            omitted_chat = inspect(pet, lambda r: r["selected_turn"]["operation"] == "long-turn")
            assert "〔正文已省略〕" in omitted_chat["history"] and not omitted_chat["selected_text"]
            search_control(pet, "back")
            assert find_text(pet, "归档消息")[0]["items"]
            readonly = search_control(pet, "view")
            assert not readonly["chat"] and "已归档" in readonly["caption"]
            search_control(pet, "back")
            # Rapid restore advances the lifecycle twice. The original signed target
            # must fail even though the conversation is readable again.
            ipc(core, "conversation_resume", **scope_fields(archived))
            ipc(core, "conversation_archive", **scope_fields(archived))
            stale = search_control(pet, "view")
            assert "刷新" in stale["status"] and stale["items"] == readonly["items"]
            assert search_control(pet, "search")["query"] == "归档消息"
            faults["unavailable"] = True
            failed = search_control(pet, "search")
            assert "升级本机 Core" in failed["status"] and failed["query"] == "归档消息"
            faults["delay"] = True
            control(pet, "conversation_manager", conversation_manager="inspect", search_action="search")
            try:
                assert entered.wait(4)
                control(pet, "conversation_manager", conversation_manager="inspect", search_action="search")
                control(pet, "conversation_manager", conversation_manager="inspect", search_action="input", text="修改后")
            finally:
                release.set()
            late = search_control(pet)
            assert late["query"] == "修改后" and "条件已更改" in late["status"]
            assert not late["more"] and late["searches"] == failed["searches"] + 1
            save(out / "summary.json", dict(unbound=True, held_operation=op, draft=active["draft"], source=source,
                 target=located["target"], highlight=located["highlight"], bound=bind_generations,
                 read_only_counts=before, same_turn=same["selected_turn"], basis=basis["basis"], archived=readonly["caption"],
                 suppressed=True, omitted_highlight=omitted["highlight"], omitted_chat_selection=omitted_chat["selected_text"], empty_pages=empty_pages, receipt=receipt["command_id"], late=late["status"], calls=calls))


def verify_pages(opts):
    from contextlib import closing
    import os
    from aetheria_m0.store import Store
    from history_search_fixture import scopes
    from live_persona_acceptance import native
    from m0.tests.provider import provider

    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    core = out / "core"
    core.mkdir()
    with closing(Store(core / "core.sqlite")) as store:
        cases = [scopes(store, size) for size in (1000, 10000)]
    results = []
    with provider() as endpoint, native(opts, core, out, synthetic=True, endpoint=endpoint) as pet:
        before = cash(core)
        for role, _, manifest in cases:
            control(pet, "character", id=role.character_id)
            inspect(pet, lambda r: not r["busy"] and r["character_id"] == role.character_id)
            open_search(pet)
            for query in ("ABC%_\\", "稀疏", "É"):
                expected = [message for _, message, text in reversed(manifest) if query in text]
                search_control(pet, "input", text=query)
                result = search_control(pet, "search")
                got, pages = [], []
                while True:
                    got.extend(result["items"])
                    assert len(result["items"]) <= 20 and result["result_bytes"] <= 120*1024
                    pages.append(dict(ids=result["items"], bytes=result["result_bytes"], more=result["more"]))
                    if not result["more"]:
                        break
                    assert len(pages) <= len(manifest) and "可继续查找" in result["status"]
                    result = search_control(pet, "more")
                assert got == expected
                results.append(dict(role=role.character_id, query=query, hits=len(got), pages=pages))
                save(out / "pages.json", results)
        assert before == cash(core) and len(endpoint.requests) == 0
        save(out / "summary.json", dict(cases=len(results), read_only_counts=before, http=0))


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--dsh", required=True, type=Path)
    parser.add_argument("--pages", action="store_true", help="compare both fixture sizes through the native result table")
    options = parser.parse_args()
    options.mode = "functional"
    (verify_pages if options.pages else run)(options)
