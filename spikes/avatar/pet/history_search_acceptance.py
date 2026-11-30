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
