"""Bind a single native renderer to the Core Character selected by the launcher."""
import asyncio
from pathlib import Path
from threading import Lock

from aetheria_m0.__main__ import request
from aetheria_m0.identity import Rejected
from aetheria_m0.outfits import LEASE, PROFILE, package
from aetheria_m0.wire import ProtocolError


class OutfitLink:
    def __init__(self, state, character, packages):
        self.state, self.character, self.packages = state, character, packages
        self.lock = Lock()
        self.lease = None
        self.closed = False

    def ipc(self, method, fields):
        return asyncio.run(request(self.state, method, **fields))

    def retire(self):
        if self.lease:
            try:
                self.ipc("outfit_retire", self.lease)
            except (OSError, EOFError, ProtocolError, TimeoutError):
                pass
            self.lease = None

    def rebind(self, character):
        with self.lock:
            if self.character != character:
                self.retire()
                self.character = character

    def close(self):
        with self.lock:
            self.closed = True
            self.retire()

    def call(self, method, body):
        with self.lock:
            if self.closed or body.get("character_id") != self.character:
                return {"error": "retired_window"}
            scope = dict(character_id=self.character, profile_id=PROFILE)
            try:
                if method == "outfit_restore":
                    state = self.ipc("outfit_state", scope)
                    if not self.lease or self.lease["core_epoch"] != state["core_epoch"]:
                        state = self.ipc("outfit_open", scope)
                        self.lease = {k: state[k] for k in LEASE}
                    return {"active": state["active"]}
                if method == "outfit_install":
                    self.packages.install(body["outfit_id"], Path(body["sample"]))
                    return {"installed": True}
                if not self.lease:
                    return {"error": "retired_window"}
                if method == "outfit_begin":
                    return self.ipc(method, {**self.lease, **package(body["outfit_id"])})
                ticket = body["ticket"]
                if any(ticket.get(k) != v for k, v in self.lease.items()):
                    return {"error": "stale_binding"}
                return self.ipc(method, ticket)
            except (OSError, EOFError, TimeoutError, ValueError, ProtocolError, Rejected) as exc:
                return {"error": str(exc) or "unavailable"}
