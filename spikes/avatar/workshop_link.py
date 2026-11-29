"""Private bridge for one scoped native pet. Only the launcher chooses the binding."""

import asyncio
from hashlib import sha256
from threading import Lock

from aetheria_m0.__main__ import request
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

    def rebind(self, scope):
        # The AppKit follower drains its old receipt/retire queue before this call.
        with self.lock:
            self.scope.update(scope)
            self.generation = 0

    def call(self, method, body):
        revision = body["revision"]
        if type(revision) is not int or not 0 <= revision < 2**53:
            raise ValueError("invalid surface revision")
        with self.lock:
            if self.closed or revision < self.revision or (method in ("workshop_receipt", "workshop_validate") and revision != self.revision):
                return {"local_end": "retired_window"}
            expected = {k: self.scope[k] for k in ("character_id", "conversation_id")}
            if body.get("binding") != expected or not self.scope["conversation_id"]:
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

    def close(self):
        with self.lock:
            self.closed = True
            if self.generation:
                try:
                    asyncio.run(request(self.state, "workshop_retire", **self.scope, generation=self.generation))
                except (EOFError, ProtocolError, OSError, TimeoutError):
                    pass
