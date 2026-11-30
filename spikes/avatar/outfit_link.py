"""Bind a single native renderer to the Core Character selected by the launcher."""
import asyncio
from functools import partial
from pathlib import Path
from threading import Lock

from base_expressions import ExpressionPackage
from outfit_import import OutfitImport
from quick_chat import conversation_choice
from work_motion import MOTIONS, MotionPackage
from aetheria_m0.__main__ import request
from aetheria_m0.identity import Rejected
from aetheria_m0.outfits import LEASE, PROFILE, package
from aetheria_m0.wire import ProtocolError, RequestRejected


class OutfitLink:
    def __init__(self, state, character, packages, conversation=None):
        self.state, self.character, self.packages = state, character, packages
        self.motions = {k: MotionPackage(packages, m) for k, m in MOTIONS.items()}
        self.expression_packs = {k: ExpressionPackage(packages, k) for k in self.motions}
        self.expressions = self.expression_packs["base"]
        self.importer = OutfitImport(packages, self.expression_packs, self.motions)
        self.lock = Lock()
        self.lease = None
        self.conversation = conversation
        self.session_generation = 0
        self.closed = False
        self.resource_cache = {}
        self.resource_lock = Lock()

    def package_status(self, key, paths, verify):
        # paths[0] is the package itself. A missing dependency of a present package is damage.
        stamps = []
        try:
            for path in paths:
                try:
                    st = path.lstat()
                    stamps.append((st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns))
                except FileNotFoundError:
                    stamps.append(None)
        except OSError:
            return "damaged"
        cached = self.resource_cache.get(key)
        if cached and stamps == cached[0]:
            return cached[1]
        status = "missing"
        if stamps[0] is not None:
            try:
                verify()
                status = "ready"
            except (ValueError, OSError):
                status = "damaged"
        self.resource_cache[key] = (stamps, status)
        return status

    def resources(self):
        """Revalidate changed packages only. Keep five small descriptors, never PNG data."""
        with self.resource_lock:
            result = {}
            for outfit, motion in self.motions.items():
                folder = self.packages.directory(package(outfit))
                static = [folder / "install.json", folder / "portrait.png"]
                result[outfit] = self.package_status(outfit, [folder, *static], partial(self.packages.read, outfit))
                key = outfit + "-motion"
                result[key] = self.package_status(key, [motion.path, *static], motion.read)
                pack = self.expression_packs[outfit]
                key = "expressions" if outfit == "base" else "work-expressions"
                result[key] = self.package_status(key, [pack.path, *static], partial(pack.image, pack.neutral))
            return result

    def ipc(self, method, fields):
        return asyncio.run(request(self.state, method, **fields))

    def retire(self):
        if self.lease:
            try:
                self.ipc("outfit_retire", self.lease)
            except (OSError, EOFError, ProtocolError, TimeoutError):
                pass
            self.lease = None

    def rebind(self, character, conversation=None):
        with self.lock:
            if (character, conversation) != (self.character, self.conversation):
                self.session_generation += 1
                self.conversation = conversation
            if self.character != character:
                self.retire()
                self.character = character

    def close(self):
        self.importer.close()
        with self.lock:
            self.closed = True
            self.retire()

    def call(self, method, body):
        if method not in ("outfit_install", "expression_install", "motion_install"):
            return self.session_call(method, body)
        checked = self.session_call(method, body)
        if not checked.get("valid"):
            return checked

        # Single-component clients still need their original binding. Recheck it
        # after waiting for the file lock, without holding the session lock for I/O.
        def authorize():
            current = self.session_call(method, body)
            if not current.get("valid"):
                raise ValueError(current.get("error", "stale_binding"))

        try:
            path = Path(body["sample"])
            if method == "outfit_install":
                self.packages.install(body["outfit_id"], path, authorize=authorize)
            elif method == "expression_install":
                self.expression_packs[body["active"]["ticket"]["outfit_id"]].install(path, authorize=authorize)
            else:
                self.motions[body["outfit_id"]].install(path, authorize=authorize)
            return {"installed": True}
        except (OSError, ValueError) as exc:
            return {"error": str(exc) or "unavailable"}

    def session_call(self, method, body):
        with self.lock:
            if not self.state or self.character == "local-avatar":
                return {"error": "no_bound_character"}
            if self.closed or body.get("character_id") != self.character:
                return {"error": "retired_window"}
            if body.get("window_session", self.session_generation) != self.session_generation:
                return {"error": "stale_binding"}
            scope = dict(character_id=self.character, profile_id=PROFILE)
            try:
                if method == "outfit_restore":
                    if self.lease:
                        try:
                            state = self.ipc("outfit_inspect", self.lease)
                        except RequestRejected as exc:
                            if str(exc) != "stale_binding":
                                raise
                            self.lease = None
                    if not self.lease:
                        state = self.ipc("outfit_open", scope)
                        self.lease = {k: state[k] for k in LEASE}
                    return {"active": state["active"], "renderer_lease": self.lease["lease"]}
                if method == "outfit_install":
                    if "expected_active" in body:
                        if not self.lease:
                            return {"error": "stale_binding"}
                        current = self.ipc("outfit_inspect", self.lease)
                        if current["active"] != body["expected_active"]:
                            return {"error": "stale_binding"}
                    return {"valid": True}
                if method == "outfit_identity":
                    char = self.ipc("character_get", {"character_id": self.character})
                    result = {"name": char["display_name"], "archived": char["state"] != "active"}
                    if body.get("conversation_id"):
                        conversation = self.ipc("conversation_status", body)
                        result.update(conversation=conversation_choice(conversation)["name"],
                                      archived=result["archived"] or conversation["state"] != "active")
                    return result
                if method == "outfit_watch":
                    result = self.ipc(method, dict(**scope, selection_id=body.get("selection_id"),
                                                   lease=self.lease["lease"] if self.lease else None))
                    if not result["owned"]:
                        self.lease = None
                    return result
                if method == "outfit_inspect_window":
                    if self.lease:
                        try:
                            return {**self.ipc("outfit_inspect", self.lease), "owned": True}
                        except RequestRejected as exc:
                            if str(exc) != "stale_binding":
                                raise
                            self.lease = None
                    return {**self.ipc("outfit_state", scope), "owned": False}
                if method == "outfit_observe":
                    return self.ipc("outfit_state", scope)
                if not self.lease:
                    return {"error": "retired_window"}
                if method in ("expression_check", "expression_install"):
                    checked = self.ipc("outfit_inspect", self.lease)
                    active = checked["active"]
                    pack = self.expression_packs.get(active["ticket"]["outfit_id"]) if active else None
                    bound = (pack and active == body.get("active") and body.get("digest") == pack.identity
                             and body.get("renderer_lease") == self.lease["lease"]
                             and all(active["ticket"].get(k) == v for k, v in pack.spec["dependency"].items()))
                    if not bound or checked["pending"]:
                        return {"valid": False, "active": active, "bound": bool(bound)}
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
                    if method == "motion_install" or body.get("scope_only"):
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
