"""Private launcher bridge for one pet window. Durable messages belong to Core."""

import asyncio
import json
from threading import Lock

from aetheria_m0.__main__ import request
from aetheria_m0.wire import ProtocolError


class QuickChat:
    def __init__(self, args, binding_changed):
        self.state = args.core_state
        self.path = args.state / "chat-binding.json"
        self.lock = Lock()
        self.closed = False
        self.binding_changed = binding_changed
        self.scope = {}
        if args.conversation:
            self.scope = dict(character_id=args.character, conversation_id=args.conversation)
        elif self.state and self.path.is_file():
            try:
                saved = json.loads(self.path.read_text())
                if saved["core"] == str(self.state.resolve()):
                    self.scope = {k: saved[k] for k in ("character_id", "conversation_id")
                                  if isinstance(saved[k], str)}
                    if len(self.scope) != 2:
                        self.scope = {}
            except (ValueError, KeyError, TypeError, OSError):
                pass

    async def choices(self, method, **fields):
        result, after = [], None
        while True:
            page = await request(self.state, method, after=after, **fields)
            for item in page["items"]:
                if item["state"] == "active":
                    if method == "character_list":
                        result.append({"id": item["character_id"], "name": item["display_name"]})
                    else:
                        result.append({"id": item["conversation_id"], "name": f"会话 {item['number']}"})
            after = page["next_cursor"]
            if not after:
                return result

    async def handle(self, key, item):
        if not self.state:
            return {"error": "no_core"}
        if key == "chat_choices":
            chars = await self.choices("character_list")
            char = item.get("character_id") or self.scope.get("character_id")
            if char not in {row["id"] for row in chars}:
                char = chars[0]["id"] if chars else None
            convs = await self.choices("conversation_list", character_id=char) if char else []
            return {"characters": chars, "character": char, "conversations": convs, "binding": self.scope}
        scope = {k: item[k] for k in ("character_id", "conversation_id") if k in item}
        if key == "chat_bind":
            if item.get("create") is True:
                row = await request(self.state, "conversation_create", character_id=scope["character_id"])
                scope["conversation_id"] = row["conversation_id"]
            self.require_active(await request(self.state, "conversation_status", **scope))
            saved = dict(core=str(self.state.resolve()), **scope)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(saved))
            temp.replace(self.path)
            self.scope = scope
            self.binding_changed(scope)
            return {"binding": scope}
        if not self.scope or scope != self.scope:
            return {"error": "stale_binding"}
        status = await request(self.state, "conversation_status", **scope)
        self.require_active(status)
        if key == "chat_submit":
            row = await request(self.state, "submit", **scope, operation=item["operation"], text=item["text"])
            return {"submitted": row["id"]}
        if key == "chat_cancel":
            return await request(self.state, "cancel", **scope, operation=item["operation"])
        if key != "chat_snapshot":
            raise ValueError("unknown chat request")
        after = item.get("seq", 0)
        high = status["history_seq"]
        reset = high < after
        if reset:
            after = 0
        rows = []
        if high > after:
            page = await request(self.state, "conversation_history", **scope,
                                 cursor=dict(conversation_id=scope["conversation_id"], after=after, as_of=high))
            rows = [{k: r[k] for k in ("kind", "content", "state", "seq")} for r in page["items"]]
            after = rows[-1]["seq"] if rows else high
        current = status["current"]
        stream = {}
        if current:
            same = current["operation"] == item.get("operation")
            stream = await request(self.state, "events", **scope, operation=current["operation"],
                                   after=item.get("offset", 0) if same else 0,
                                   generation=item.get("epoch") if same else None)
        return {"rows": rows, "seq": after, "more": after < high, "reset": reset, "current": current,
                "stream": stream, "number": status["number"]}

    @staticmethod
    def require_active(status):
        if status["state"] != "active" or status["character_state"] != "active":
            raise ProtocolError("archived")

    def close(self):
        with self.lock:
            self.closed = True

    def call(self, key, item):
        with self.lock:
            if self.closed:
                return {"error": "stale_binding"}
            try:
                return asyncio.run(self.handle(key, item))
            except ProtocolError as exc:
                return {"error": str(exc)}
            except (EOFError, OSError, TimeoutError):
                return {"error": "unavailable"}
