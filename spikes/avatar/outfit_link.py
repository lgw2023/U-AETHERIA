"""Bind a single native renderer to the Core Character selected by the launcher."""
import asyncio
from pathlib import Path
from threading import Lock

from base_expressions import DIGEST, ExpressionPackage
from work_motion import MOTIONS, MotionPackage
from aetheria_m0.__main__ import request
from aetheria_m0.identity import Rejected
from aetheria_m0.outfits import LEASE, PROFILE, package
from aetheria_m0.wire import ProtocolError, RequestRejected


class OutfitLink:
    def __init__(self, state, character, packages):
        self.state, self.character, self.packages = state, character, packages
        self.motions = {k: MotionPackage(packages, m) for k, m in MOTIONS.items()}
        self.expressions = ExpressionPackage(packages)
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
                    return {"active": state["active"], "renderer_lease": self.lease["lease"]}
                if method == "outfit_install":
                    self.packages.install(body["outfit_id"], Path(body["sample"]))
                    return {"installed": True}
                if method == "outfit_observe":
                    return self.ipc("outfit_state", scope)
                if not self.lease:
                    return {"error": "retired_window"}
                if method in ("expression_check", "expression_install"):
                    checked = self.ipc("outfit_inspect", self.lease)
                    active = checked["active"]
                    bound = (active and active == body.get("active") and body.get("digest") == DIGEST
                             and body.get("renderer_lease") == self.lease["lease"]
                             and all(active["ticket"].get(k) == v for k, v in package("base").items()))
                    if not bound or checked["pending"]:
                        return {"valid": False, "active": active, "bound": bool(bound)}
                    if method == "expression_install":
                        self.expressions.install(Path(body["sample"]))
                        return {"installed": True}
                    return {"valid": True, "bound": True}
                if method in ("motion_check", "motion_install"):
                    pack = self.motions.get(body.get("outfit_id"))
                    checked = self.ipc("outfit_inspect", self.lease)
                    active = checked["active"]
                    if not pack or body.get("digest") != pack.motion.digest or checked["pending"] or not active:
                        return {"valid": False}
                    dependency = package(pack.motion.outfit)
                    if active != body.get("active") or any(active["ticket"].get(k) != v for k, v in dependency.items()):
                        return {"valid": False}
                    if method == "motion_install":
                        pack.install(Path(body["sample"]))
                        return {"installed": True}
                    if body.get("scope_only"):
                        return {"valid": True}
                    try:
                        revision = pack.revision()
                    except FileNotFoundError:
                        return {"valid": True} if body.get("verify") else {"valid": True, "revision": "missing"}
                    if body.get("verify") and pack.verified_revision != revision:
                        pack.read()
                    return {"valid": True, "revision": revision}
                if method == "outfit_begin":
                    return self.ipc(method, {**self.lease, **package(body["outfit_id"])})
                ticket = body["ticket"]
                if any(ticket.get(k) != v for k, v in self.lease.items()):
                    return {"error": "stale_binding"}
                return self.ipc(method, ticket)
            except (OSError, EOFError, TimeoutError, ValueError, ProtocolError, Rejected) as exc:
                if (method in ("motion_check", "expression_check", "expression_install")
                        and isinstance(exc, RequestRejected) and str(exc) == "stale_binding"):
                    self.lease = None
                return {"error": str(exc) or "unavailable"}
