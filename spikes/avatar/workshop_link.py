"""Private bridge for one scoped native pet. Only the launcher chooses the binding."""

import asyncio
import os
import re
from hashlib import sha256
from threading import Lock
from uuid import uuid4

from aetheria_m0.__main__ import request
from aetheria_m0.proactive import PRESENCE_OPTIONAL, SETTINGS, SURFACE
from aetheria_m0.wire import ProtocolError, RequestRejected


class WorkshopLink:
    def __init__(self, args, catalog, epoch):
        self.catalog, self.epoch = catalog, epoch
        self.state = args.core_state
        self.scope = dict(character_id=args.character, conversation_id=args.conversation,
                          surface_id=sha256(str(args.state.resolve()).encode()).hexdigest())
        self.closed = False
        self.revision = -1
        self.generation = 0
        self.lock = Lock()
        self.pet_surface = self.companion_surface = uuid4().hex
        self.desktop_enabled = bool(re.fullmatch("[0-9a-f]{32}", os.getenv("AETHERIA_DEV_METAL_DESKTOP", "")))
        self.companion_present = False
        self.auto_followup_supported = None

    def rebind(self, scope):
        # The AppKit follower drains its old receipt/retire queue before this call.
        with self.lock:
            self.retire_companion()
            self.scope = {**scope, "surface_id": self.scope["surface_id"]}
            self.generation = 0

    def call(self, method, body):
        revision = body["revision"]
        if type(revision) is not int or not 0 <= revision < 2**53:
            raise ValueError("invalid surface revision")
        with self.lock:
            if self.closed or revision < self.revision or (method in ("workshop_receipt", "workshop_validate") and revision != self.revision):
                return {"local_end": "retired_window"}
            expected = {k: self.scope.get(k) for k in ("character_id", "conversation_id")}
            if body.get("binding") != expected or not self.scope.get("conversation_id"):
                if method == "workshop_receipt":
                    return {"local_end": "stale_binding"}
                return {"semantic_state": "idle"}
            if revision > self.revision:
                self.generation = self.catalog.retire_window(self.epoch, 0)
                self.revision = revision
            fields = {}
            if method in ("workshop_receipt", "workshop_validate"):
                if body.get("generation") != self.generation:
                    return {"local_end": "retired_window"}
                fields = {k: body[k] for k in ("command_id", "core_epoch", "operation", "turn_id")}
                if method == "workshop_receipt":
                    fields["stages"] = body["stages"]
            if "outfit_scope" in body:
                fields["outfit_scope"] = body["outfit_scope"]
            try:
                return asyncio.run(request(self.state, method, **self.scope, **fields, generation=self.generation))
            except RequestRejected as exc:
                reason = str(exc)
                if reason in ("unavailable", "stopping"):
                    return {"unavailable": reason}
                return {"rejected": reason}
            except (EOFError, ProtocolError, OSError, TimeoutError) as exc:
                return {"unavailable": str(exc) if isinstance(exc, ProtocolError) else type(exc).__name__}

    def companion(self, method, body):
        with self.lock:
            scope = {key: self.scope.get(key) for key in ("character_id", "conversation_id")}
            if self.closed or not all(scope.values()) or body.get("binding") != scope:
                return {"error": "stale_binding"}
            settings = method in SETTINGS
            fields = (SETTINGS if settings else SURFACE)[method]
            if method == "proactive_presence":
                fields = fields | (body.keys() & PRESENCE_OPTIONAL)
                # Local routing only. A delayed receipt cannot choose its own surface.
                body = body.copy()
                desktop = body.pop("desktop", False)
                if type(desktop) is not bool or (desktop and not self.desktop_enabled):
                    return {"error": "invalid_request"}
            if method == "proactive_settle" and "visual" in body:
                fields = fields | {"visual"}
            if body.keys() != fields | {"binding"}:
                return {"error": "invalid_request"}
            try:
                params = {**scope, **{key: body[key] for key in fields}}
                if settings:
                    owner = asyncio.run(request(self.state, "owner"))
                    self.auto_followup_supported = owner.get("proactive_auto_followup") == 1
                    if owner.get("proactive_companion") != 1:
                        return {"error": "unsupported_version"}
                    if (method == "proactive_configure" and isinstance(params.get("change"), dict)
                            and params["change"].get("content_mode") == "model" and not owner.get("proactive_generation")):
                        return {"error": "unsupported_version"}
                    params["owner_id"] = owner["owner_id"]
                else:
                    if method == "proactive_presence":
                        surface = ("metal-" if desktop else "") + self.pet_surface
                        if surface != self.companion_surface:
                            self.retire_companion()
                            # Even on a lost reply Core rejects a competing
                            # presence until the original lease is gone.
                            self.companion_surface = surface
                    params["surface_id"] = self.companion_surface
                if method == "proactive_presence":
                    if params.get("auto_followup") is True and self.auto_followup_supported is None:
                        owner = asyncio.run(request(self.state, "owner"))
                        self.auto_followup_supported = owner.get("proactive_auto_followup") == 1
                    if not self.auto_followup_supported:
                        params.pop("auto_followup", None)
                    self.companion_present = True
                return asyncio.run(request(self.state, method, **params))
            except RequestRejected as exc:
                return {"error": str(exc)}
            except (EOFError, ProtocolError, OSError, TimeoutError):
                return {"error": "unavailable"}

    def retire_companion(self):
        if not self.companion_present:
            return
        self.companion_present = False
        try:
            asyncio.run(request(self.state, "proactive_retire", surface_id=self.companion_surface,
                                character_id=self.scope["character_id"], conversation_id=self.scope["conversation_id"]))
        except (EOFError, ProtocolError, OSError, TimeoutError):
            pass

    def close(self):
        with self.lock:
            self.closed = True
            self.retire_companion()
            if self.generation:
                try:
                    asyncio.run(request(self.state, "workshop_retire", **self.scope, generation=self.generation))
                except (EOFError, ProtocolError, OSError, TimeoutError):
                    pass
