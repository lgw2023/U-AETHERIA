"""Exercise native A27 controls using only a fixture receiver and isolated data."""
import json
import time

from aetheria_m0.assisted_claim import INSTRUCTION
from assisted_persona_acceptance import reply as reflection_reply
from history_window_acceptance import save
from memory_acceptance import act, memory, settled
from persona_review_acceptance import chat_turn
from quick_chat_acceptance import ipc, open_chat

FACT = "工作日里，我更爱喝冰滴咖啡。"


def reply(text, archive):
    if archive is None and text==FACT:
        return json.dumps(dict(kind="fact",topic="preference.drink",quote=text,value=text[:-1],qualifiers=["工作日"]),
                          ensure_ascii=False)
    return reflection_reply(text,archive)


def manager(pet):
    act(pet,"open")
    act(pet,"cognition")
    return settled(pet,lambda r:r["cognition_sheet"].startswith("持续认知"))


def choose(pet, choice, expected):
    memory(pet,"cognition_choose",choice=choice)
    return settled(pet,lambda r:expected in r["cognition_sheet"] or expected in r["cognition_state"])


def back(pet):
    memory(pet,"cognition_back")
    settled(pet,lambda r:not r["cognition_sheet"])
    memory(pet,"close")


def automatic(pet, core, endpoint, scope, out):
    chat = open_chat(pet)["scope"]
    fields = scope._asdict()
    def status():
        return ipc(core,"cognition_status",**fields)
    assert "已关闭" in manager(pet)["cognition_state"]
    back(pet)
    chat_turn(pet,endpoint,chat,"我喜欢喝茶。")
    assert not status()["items"]
    manager(pet)
    choose(pet,"local","本机来源登记：已开启")
    back(pet)
    chat_turn(pet,endpoint,chat,"我喜欢喝豆浆。")
    assert len(status()["items"])==1 and len(endpoint.requests)==2
    manager(pet)
    choose(pet,"review","授权后台提取待审记忆")
    memory(pet,"cognition_confirm")
    settled(pet,lambda r:"云端完整消息发现：仅有原后台提取授权" in r["cognition_state"])
    assert status()["maximum"] == 3
    back(pet)
    chat_turn(pet,endpoint,chat,FACT)
    deadline = time.monotonic()+45
    while time.monotonic()<deadline:
        s=status()
        if s["pending"]==1:
            break
        time.sleep(.2)
    assert s["pending"]==1 and s["used"]==s["sent"]==1,s
    payload=endpoint.requests[-1]
    assert set(payload)=={"model","max_tokens","stream","system","messages"}
    assert payload["system"]==INSTRUCTION and payload["messages"]==[dict(role="user",content=[dict(type="text",text=FACT)])]
    row=act(pet,"open")
    if not row["target"]:
        row=act(pet,"refresh")
    assert FACT in row["evidence"],row
    assert "已接受" in act(pet,"accept")["notice"]
    memory(pet,"close")
    save(out/"continuous-preflight.json",dict(state=s,body=payload,http=len(endpoint.requests)))


def pause(pet,core,endpoint,scope,out):
    before=len(endpoint.requests)
    manager(pet)
    choose(pet,"paused","已暂停")
    back(pet)
    status=ipc(core,"cognition_status",**scope._asdict())
    assert status["mode"]=="paused" and status["used"]==status["sent"]==1 and len(endpoint.requests)==before
    save(out/"paused.json",dict(state=status,http=before))
