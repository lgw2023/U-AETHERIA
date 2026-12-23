"""Private launcher bridge for one pet window. Durable messages belong to Core."""

import asyncio
import json
import os
from threading import Lock
from uuid import uuid4

from aetheria_m0.__main__ import request
from aetheria_m0.history_search import SEARCH_FIELDS
from aetheria_m0.memory_overview import METHOD as OVERVIEW, FIELDS as OVERVIEW_FIELDS
from aetheria_m0.conversation import CONVERSATION_FIELDS, RESET, RESET_PREVIEW
from aetheria_m0.social_companion import METHODS as COMPANION_METHODS
from aetheria_m0.core import valid_id
from aetheria_m0.store import retry_key
from aetheria_m0.service_settings import METHODS as SERVICE_METHODS, INPUTS as SERVICE_INPUTS, document as service_document
from aetheria_m0.identity import Rejected, profile_fields
from aetheria_m0.wire import ProtocolError, RequestRejected


SOCIAL_METHODS = COMPANION_METHODS - {"social_select_profile"}

LIFECYCLE_METHODS = {
    "manage_list": "character_manage_list",
    "manage_copy": "character_copy_receipted",
    "manage_archive": "character_archive_receipted",
    "manage_restore": "character_restore_receipted",
}


CONVERSATION_METHODS = CONVERSATION_FIELDS.keys() | {"chat_prepare_create", "chat_ack_create"}
DEFINITIVE_WRITE_ERRORS = {"archived", "version_conflict", "not_found", "invalid_request", "id_conflict"}

PROFILE_METHODS = {
    "profile_get": "character_get",
    "profile_create": "character_create_receipted",
    "profile_edit": "character_edit_active_receipted",
}
PERSONA_FIELDS = {
    "persona_get": ("persona_version",),
    "persona_versions": ("after", "limit"),
    "persona_candidates": ("after", "limit", "pending_only"),
    "persona_inspect": ("candidate_id",),
    "persona_control": ("request_key", "change"),
    "persona_evaluate": ("memory_id", "memory_version", "permission_version", "expected_persona_version", "allow"),
    "persona_audit": ("after", "limit"),
    "persona_memories": ("cursor", "limit"),
    "persona_sources": ("memory_id", "memory_version", "after", "limit"),
}
REVIEW_TARGET = {"candidate_id", "expected_candidate_version"}
PERSONA_CHANGES = {
    "edit": {"field_id", "value"}, "edit_candidate": REVIEW_TARGET | {"value"},
    "accept": REVIEW_TARGET, "reject": REVIEW_TARGET, "lock": {"field_id", "locked"},
    "pause": {"paused"}, "rollback": {"target_version"},
}
PROFILE_KEYS = {"display_name", "description", "language"}


# Only the on-demand memory controls cross this independent bridge.
from aetheria_m0.continuous_memory import COMMANDS as COGNITION_FIELDS
from aetheria_m0.assisted_persona import COMMANDS as REFLECTION_FIELDS
from aetheria_m0.assisted_memory import FIELDS as ASSISTED_FIELDS

MEMORY_FIELDS = {
    OVERVIEW: (),
    **ASSISTED_FIELDS,
    **COGNITION_FIELDS,
    **REFLECTION_FIELDS,
    "turn_persona_context": ("operation", "turn_id"),
    "turn_memory_context": ("operation", "turn_id"),
    "memory_candidates": ("after", "limit"),
    "memory_search": ("cursor", "query", "limit"),
    "memory_inspect": ("candidate_id",),
    "memory_evidence": ("candidate_id", "memory_id", "memory_version", "after", "limit"),
    "memory_review": ("target_id", "request_key", "change"),
    "memory_extract": ("source_event_id", "allow"),
}


def conversation_choice(row):
    return {"id": row["conversation_id"], "name": row.get("title") or f"会话 {row['number']}",
            "state": row["state"]}


def basic_card(card):
    return {k: card[k] for k in (*PROFILE_KEYS, "version", "character_id", "state")}


class QuickChat:
    def __init__(self, args, binding_changed):
        self.state = args.core_state
        self.path = args.state / "chat-binding.json"
        self.lock = Lock()
        self.memory_lock = Lock()
        self.extraction_lock = Lock()
        self.extraction_request = None
        self.reflection_request = None
        self.profile_lock = Lock()
        self.lifecycle_lock = Lock()
        self.conversation_lock = Lock()
        self.creation_path = args.state / "chat-create-pending"
        self.service_lock = Lock()
        self.persona_lock = Lock()
        self.generation = 0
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

    async def characters(self):
        result, after = [], None
        while True:
            page = await request(self.state, "character_list", after=after)
            for item in page["items"]:
                if item["state"] == "active":
                    result.append({"id": item["character_id"], "name": item["display_name"]})
            after = page["next_cursor"]
            if not after:
                return result

    async def conversation_choices(self, owner, character, binding):
        if character is None:
            return []
        scoped = dict(character_id=character)
        if owner.get("conversation_manager") == 1:
            page = await request(self.state, "conversation_manage_list", **scoped,
                                 owner_id=owner["owner_id"], filter_state="active")
            choices = [conversation_choice(row) for row in page["items"]]
        else:
            page = await request(self.state, "conversation_list", **scoped)
            choices = [conversation_choice(row) for row in page["items"] if row["state"] == "active"]
        if binding.get("character_id") == character and not any(
            item["id"] == binding["conversation_id"] for item in choices
        ):
            try:
                current = await request(self.state, "conversation_status", **binding)
            except RequestRejected as exc:
                if str(exc) != "not_found":
                    raise
            else:
                choices.insert(0, conversation_choice(current))
        return choices

    def creation_file(self, owner, character):
        return self.creation_path / f"{owner}-{character}.json"

    async def conversation(self, method, item):
        if not isinstance(item, dict):
            return {"error": "invalid_request"}
        owner = await request(self.state, "owner")
        if method in SEARCH_FIELDS and owner.get("history_search") != 1:
            return {"error": "search_unavailable"}
        if method in (RESET, RESET_PREVIEW):
            if owner.get("context_reset") != 1:
                return {"error": "reset_unavailable"}
            if not self.scope or any(item.get(k) != v for k, v in self.scope.items()):
                return {"error": "stale_binding"}
        if owner.get("conversation_manager") != 1:
            return {"error": "conversation_unavailable"}
        if owner["owner_id"] != item.get("owner_id"):
            return {"error": "stale_owner"}
        character = item.get("character_id")
        if not valid_id(character):
            return {"error": "invalid_request"}
        if method in CONVERSATION_FIELDS:
            if item.keys() - CONVERSATION_FIELDS[method]:
                return {"error": "invalid_request"}
            return await request(self.state, method, **item)

        path = self.creation_file(item["owner_id"], character)
        if method == "chat_ack_create":
            if path.is_file() and json.loads(path.read_text())["request_key"] == item.get("request_key"):
                path.unlink()
            return {"acknowledged": True}

        if path.is_file():
            pending = json.loads(path.read_text())
        else:
            profile = await request(self.state, "character_get", character_id=character)
            pending = dict(owner_id=item["owner_id"], character_id=character, request_key=uuid4().hex,
                           expected_permission_version=profile["permission_version"])
            self.creation_path.mkdir(mode=0o700, exist_ok=True)
            temp = path.with_suffix(".tmp")
            with temp.open("w") as stream:
                json.dump(pending, stream)
                stream.flush()
                os.fsync(stream.fileno())
            temp.replace(path)
        try:
            result = await request(self.state, "conversation_create_receipted", **pending)
        except RequestRejected as exc:
            if str(exc) in DEFINITIVE_WRITE_ERRORS:
                path.unlink(missing_ok=True)
            raise
        return {**result, "request_key": pending["request_key"]}

    async def chat_route(self, status, *, check_disk=False):
        route = status.get("route")
        if not route or route.get("mode") == "synthetic":
            return route
        basis = status.get("basis_revision")
        if check_disk or (basis and route.get("runtime") == "ready" and route.get("grant") != basis[-1]):
            settings = await self.service("service_status", {})
            if settings.get("revision"):
                route = {**route, "service_revision": settings["revision"]}
            if settings.get("disk_changed"):
                return {**route, "status": "configuration_changed", "memory_available": False}
        return route

    async def handle(self, key, item):
        if not self.state:
            return {"error": "no_core"}
        if key in CONVERSATION_METHODS:
            return await self.conversation(key, item)
        if key in SERVICE_METHODS:
            return await self.service(key, item)
        if key in LIFECYCLE_METHODS:
            return await self.lifecycle(key, item)
        if key in SOCIAL_METHODS:
            return await request(self.state, key, **item)
        if key in PERSONA_FIELDS:
            return await self.persona(key, item)
        if key in PROFILE_METHODS:
            return await self.profile(key, item)
        if key == "chat_choices":
            chars = await self.characters()
            binding = self.scope
            char = item.get("character_id") or binding.get("character_id")
            if char not in {row["id"] for row in chars}:
                char = chars[0]["id"] if chars else None
            status = await request(self.state, "status")
            owner = await request(self.state, "owner")
            convs = await self.conversation_choices(owner, char, binding)
            return {"proactive_followup": owner.get("proactive_followup", 0),
                    "proactive_auto_followup": owner.get("proactive_auto_followup", 0),
                    "proactive_companion": owner.get("proactive_companion", 0),
                    "memory_overview": owner.get("memory_overview", 0),
                    "continuous_memory": owner.get("continuous_memory",0), "role_observation": owner.get("role_observation",0), "assisted_memory": owner.get("assisted_memory",0), "owner_id": owner["owner_id"], "profile_receipts": owner.get("profile_receipts", 0),
                    "lifecycle_receipts": owner.get("lifecycle_receipts", 0),
                    "conversation_manager": owner.get("conversation_manager", 0),
                    "pending_create": bool(char and owner.get("conversation_manager") == 1
                                           and self.creation_file(owner["owner_id"], char).is_file()),
                    "social_companion": owner.get("social_companion", 0),
                    "persona_review": owner.get("persona_review", 0),
                    "context_mode": status.get("context_mode"), "route": await self.chat_route(status, check_disk=owner.get("service_settings") == 1), "characters": chars, "character": char, "conversations": convs, "binding": binding}
        scope = {k: item[k] for k in ("character_id", "conversation_id") if k in item}
        if key == "chat_bind":
            if item.get("create") is True:
                return {"error": "conversation_unavailable"}
            status = await request(self.state, "conversation_status", **scope)
            if item.get("owner_id") and status.get("owner_id") != item["owner_id"]:
                return {"error": "stale_owner"}
            self.require_active(status)
            if "target" in item:
                checked = await self.conversation("conversation_locate", dict(scope, owner_id=item.get("owner_id"), target=item["target"]))
                if checked.get("error"):
                    return checked
                self.require_active(checked)
            switched = False
            if self.scope and self.scope!=scope:
                owner = await request(self.state, "owner")
                if owner.get("cognition_follow") == 1 and self.scope["character_id"] == scope["character_id"]:
                    # Drain old surface pulses before the new scope becomes active.
                    await asyncio.to_thread(self.binding_changed, scope)
                    try:
                        await request(self.state, "cognition_switch", owner_id=owner["owner_id"], **self.scope,
                                      next_conversation_id=scope["conversation_id"])
                    except Exception:
                        await asyncio.to_thread(self.binding_changed, self.scope)
                        raise
                    switched = True
                elif owner.get("continuous_memory")==1:
                    await request(self.state, "cognition_depart", owner_id=owner["owner_id"], **self.scope)
            saved = dict(core=str(self.state.resolve()), **scope)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(saved))
            temp.replace(self.path)
            await asyncio.to_thread(self.retire_extraction, scope)
            if not switched:
                await asyncio.to_thread(self.binding_changed, scope)
            return {"binding": scope}
        if not self.scope or scope != self.scope:
            return {"error": "stale_binding"}
        status = await request(self.state, "conversation_status", **scope)
        archived = status["character_state"] != "active" or status["state"] != "active"
        if key != "chat_snapshot":
            self.require_active(status)
        if key == "chat_submit" and "retry_of" in item:
            original = item["retry_of"]
            owner = status.get("owner_id")
            if (not valid_id(original) or not owner or item.get("owner_id") != owner
                    or item.get("binding_generation") != self.generation
                    or item.get("context_generation") != status.get("context_generation", 1)):
                return {"error": "stale_binding"}
            receipt = await request(self.state, "get", **scope, operation=original,
                                    owner_id=owner, projection="send_receipt")
            if receipt["turn_state"] != "unknown":
                return {"settled": receipt["turn_state"]}
            operation = retry_key(original)
            try:
                row = await request(self.state, "submit", **scope, owner_id=owner,
                                    operation=operation, retry_of=original)
            except RequestRejected:
                raise
            except (ProtocolError, EOFError, OSError, TimeoutError):
                return {"verify": operation}
            return {"submitted": row["id"]}
        if key == "chat_submit":
            row = await request(self.state, "submit", **scope, operation=item["operation"], text=item["text"])
            return {"submitted": row["id"]}
        if key == "chat_cancel":
            return await request(self.state, "cancel", **scope, operation=item["operation"])
        if key != "chat_snapshot":
            raise ValueError("unknown chat request")
        high = status["history_seq"]
        page = None
        page_error = None
        mode = item.get("read", "latest")
        epoch = status.get("basis_revision")
        scope_version = [status.get("owner_id"), status.get("version"), epoch[0] if epoch else None,
                         epoch[2] if epoch else None]
        generation = status.get("context_generation", 1)
        if generation > 1:
            scope_version.append(generation)
        rotated = item.get("scope_version") != scope_version
        if status.get("history_window") != 1:
            page_error = "history_unavailable"
        elif mode == "locate" and (not rotated or item.get("scope_version") is None):
            try:
                located = await self.conversation("conversation_locate", dict(scope, owner_id=status["owner_id"], target=item.get("target")))
            except (ProtocolError, EOFError, OSError, TimeoutError) as exc:
                located = {"error": str(exc) if isinstance(exc, RequestRejected) else "unavailable"}
            page, page_error = located.get("page"), located.get("error")
            if page and (page["permission"] != scope_version[3] or page["lifecycle"] != scope_version[1]):
                page, page_error = None, "invalid_cursor"
        elif mode in ("older", "newer", "latest", "all") or (mode == "follow" and item.get("seq") != high) or rotated:
            cursor = item.get("cursor") if mode in ("older", "newer") and not rotated else None
            try:
                current_page = generation > 1 and (rotated or (mode not in ("older", "newer", "all"))
                                                   or (cursor and "context_generation" in cursor))
                method = "conversation_context_window" if current_page else "conversation_history_window"
                page = await request(self.state, method, **scope,
                                     owner_id=status["owner_id"], cursor=cursor)
                if current_page and page.get("context_generation") != generation:
                    return {"error": "stale_binding"}
                if page["lifecycle"] != scope_version[1] or page["permission"] != scope_version[3]:
                    return {"error": "stale_binding"}
            except (ProtocolError, EOFError, OSError, TimeoutError) as exc:
                page_error = str(exc) if isinstance(exc, RequestRejected) else "unavailable"
        receipt = None
        operation = item.get("pending_operation")
        if operation and not archived and status.get("history_window") == 1 and item.get("pending_owner") == status.get("owner_id"):
            try:
                result = await request(self.state, "get", **scope, operation=operation, owner_id=status["owner_id"],
                                       projection="send_receipt")
                receipt = {"operation": operation, "state": result["turn_state"]}
            except RequestRejected as exc:
                receipt = {"operation": operation, "state": "not_found" if str(exc) == "not_found" else "pending"}
            except (ProtocolError, EOFError, OSError, TimeoutError):
                receipt = {"operation": operation, "state": "pending"}
        current = None if archived else status["current"]
        stream = {}
        if (page is None or page["as_of"] == high) and current and current.get("turn_id") and current["state"] == "running":
            stream = await request(self.state, "stream_prefix", **scope, operation=current["operation"],
                                   turn_id=current["turn_id"])
        revision = status.get("basis_revision")
        route = await self.chat_route(status, check_disk=item.get("observe_service") is True)
        return {"archived": archived, "context_generation": generation,
                "pending_receipt": status.get("pending_receipt"),
                "memory_receipts": {**status.get("memory_states", {}), **status.get("memory_receipts", {})},
                "ending_reset_reply": status.get("ending_reset_reply", False), "character_state": status["character_state"], "owner_id": status.get("owner_id"),
                "permission_version": revision[2] if revision else None,
                "overview_stamp": [revision[2], status["version"], generation] if revision else None,
                "core_generation": revision[0] if revision else None,
                "binding_generation": self.generation, "page": page, "page_error": page_error, "high": high,
                "scope_version": scope_version, "receipt": receipt, "current": current,
                "basis_revision": status.get("basis_revision"), "stream": stream, "number": status["number"], "conversation_version": status.get("version"), "title": status.get("title"), "context_mode": status.get("context_mode"), "route": route}

    async def service(self, method, item):
        owner = await request(self.state, "owner")
        if owner.get("service_settings") != 1:
            status = await request(self.state, "status")
            return {"state": "unsupported", "adapter": status.get("adapter", "unknown")}
        if method == "service_status" and not item:
            item = {k:owner[k] for k in ("owner_id", "host_id")}
        if not isinstance(item, dict) or item.keys() != SERVICE_INPUTS[method]:
            return {"error": "invalid_request"}
        if "draft" in item:
            try:
                service_document(item["draft"])
            except Rejected:
                return {"error": "invalid_request"}
        return await request(self.state, method, **item)

    async def persona(self, method, item):
        scope_keys = {"owner_id", "character_id"}
        if not isinstance(item, dict) or not scope_keys <= item.keys() or item.keys() - scope_keys - set(PERSONA_FIELDS[method]):
            return {"error": "invalid_request"}
        owner = await request(self.state, "owner")
        if owner["owner_id"] != item["owner_id"]:
            return {"error": "stale_owner"}
        if owner.get("persona_review") != 1:
            return {"error": "persona_unavailable"}
        if method == "persona_control":
            change = item.get("change")
            if not isinstance(change, dict) or not isinstance(change.get("action"), str):
                return {"error": "invalid_request"}
            keys = PERSONA_CHANGES.get(change["action"])
            if keys is None or change.keys() != keys | {"action", "expected_persona_version"}:
                return {"error": "invalid_request"}
        if method not in ("persona_memories", "persona_sources"):
            return await request(self.state, method, **item)
        character = item["character_id"]
        scope = {"owner_id": owner["owner_id"], "character_id": character}
        card = await request(self.state, "character_get", character_id=character)
        if card["owner_id"] != item["owner_id"] or card["state"] != "active":
            return {"error": "evidence_unavailable"}
        fields = {key: item[key] for key in PERSONA_FIELDS[method] if key in item}
        if method == "persona_sources":
            return await request(self.state, "memory_evidence", **scope,
                                 subject_actor_id=card["actor_id"], **fields)
        page = await request(self.state, "memory_search", **scope,
                             query={"subject_actor_id": card["actor_id"]}, **fields)
        return {**page, "items": [{k: row[k] for k in ("id", "version", "permission_version", "content")}
                                  for row in page["items"] if row["memory_type"] in ("fact", "summary")]}

    async def lifecycle(self, key, item):
        if not isinstance(item, dict):
            return {"error": "invalid_request"}
        owner = await request(self.state, "owner")
        if owner["owner_id"] != item.get("owner_id"):
            return {"error": "stale_owner"}
        if owner.get("lifecycle_receipts") != 1:
            return {"error": "lifecycle_unavailable"}
        if key == "manage_list":
            if item.keys() - {"owner_id", "filter_state", "after", "start_at"}:
                return {"error": "invalid_request"}
            page = await request(self.state, LIFECYCLE_METHODS[key], **item)
            return {**page, "items": [basic_card(card) for card in page["items"]]}
        required = {"owner_id", "character_id", "expected_version", "request_key"}
        if key == "manage_copy":
            required.add("display_name")
        if item.keys() != required:
            return {"error": "invalid_request"}
        try:
            receipt = await request(self.state, LIFECYCLE_METHODS[key], **item)
        except RequestRejected as exc:
            if str(exc) not in ("version_conflict", "archived"):
                raise
            current = await self.profile("profile_get", {k: item[k] for k in ("character_id", "owner_id")})
            return {"error": str(exc), **current}
        current = await self.profile("profile_get", dict(character_id=receipt["character_id"], owner_id=item["owner_id"]))
        return {"receipt": basic_card(receipt), **current}

    async def profile(self, key, item):
        method = PROFILE_METHODS[key]
        allowed = {"owner_id"}
        if key != "profile_create":
            allowed.add("character_id")
        if key != "profile_get":
            allowed.update(("request_key", "profile"))
        if key == "profile_edit":
            allowed.add("expected_version")
        if not isinstance(item, dict) or item.keys() != allowed:
            return {"error": "invalid_request"}
        if key != "profile_get":
            fields = item["profile"]
            if not isinstance(fields, dict) or not fields or fields.keys() - PROFILE_KEYS:
                return {"error": "invalid_request"}
        if key == "profile_get":
            profile = await request(self.state, method, character_id=item["character_id"])
            if profile["owner_id"] != item["owner_id"]:
                return {"error": "stale_owner"}
            return {"current": basic_card(profile)}
        try:
            result = await request(self.state, method, **item)
        except RequestRejected as exc:
            if str(exc) == "invalid_request":
                for field, value in fields.items():
                    try:
                        profile_fields({field: value})
                    except Rejected:
                        return {"error": "invalid_request", "field": field}
                if key == "profile_edit":
                    owner = await request(self.state, "owner")
                    if owner["owner_id"] != item["owner_id"]:
                        return {"error": "stale_owner"}
                    if owner.get("lifecycle_receipts") != 1:
                        return {"error": "lifecycle_unavailable"}
            if str(exc) not in ("version_conflict", "archived"):
                raise
            current = await self.profile("profile_get", {k: item[k] for k in ("owner_id", "character_id")})
            return {**current, "error": current.get("error", str(exc))}
        current = await self.profile("profile_get", {"owner_id": item["owner_id"],
                                                      "character_id": result["character_id"]})
        return {**current, "receipt": basic_card(result)}

    async def memory(self, method, item):
        scope = self.scope

        def bound():
            return (not self.closed and scope and self.scope is scope
                    and item.get("binding_generation") == self.generation
                    and all(item.get(k) == v for k, v in scope.items()))

        if method == OVERVIEW and (not isinstance(item, dict)
                                   or item.keys() != OVERVIEW_FIELDS | {"binding_generation"}
                                   or type(item["binding_generation"]) is not int):
            return {"error": "invalid_request"}
        if not bound():
            return {"error": "stale_binding"}
        if method == OVERVIEW:
            owner = await request(self.state, "owner")
            if item["owner_id"] != owner["owner_id"]:
                return {"error": "stale_owner"}
            if owner.get("memory_overview") != 1:
                return {"error": "overview_unsupported"}
            if not bound():
                return {"error": "stale_binding"}
            result = await request(self.state, method, **{k: item[k] for k in OVERVIEW_FIELDS})
            return result if bound() else {"error": "stale_binding"}
        status = await request(self.state, "conversation_status", **scope)
        if "owner_id" in item and item["owner_id"] != status.get("owner_id"):
            return {"error": "stale_owner"}
        self.require_active(status)
        fields = {k: item[k] for k in MEMORY_FIELDS[method] if k in item}
        if method in ("observation_source", "observation_record", "memory_extract", "assisted_source", "assisted_preview", "assisted_confirm"):
            seq = item.get("seq")
            if type(seq) is not int or not 1 <= seq <= status["history_seq"]:
                return {"error": "evidence_unavailable"}
            page = await request(self.state, "conversation_history", **scope, limit=1,
                                 cursor=dict(conversation_id=scope["conversation_id"], after=seq-1, as_of=seq))
            rows = page["items"]
            if (not rows or rows[0]["kind"] != "user" or not rows[0].get("source_event_id")
                    or rows[0]["source_event_id"] != fields.get("source_event_id")):
                return {"error": "evidence_unavailable"}
        if not bound():
            return {"error": "stale_binding"}
        if method in ("turn_memory_context", "turn_persona_context"):
            result = await request(self.state, method, **scope, **fields)
            if not bound() or any(result[k] != fields[k] for k in ("operation", "turn_id")):
                return {"error": "stale_binding"}
            if method == "turn_persona_context":
                return {k: result[k] for k in ("route", "persona_enabled", "bound", "version", "items",
                                                "trimmed", "excluded", "ineligible", "expires_at", "basis_revision") if k in result}
            # Native selection already identifies the turn. Keep manifest identifiers in Core diagnostics.
            return {"route": result.get("route", {}), "memory_enabled": bool(result.get("memory_enabled")),
                    "turn_mode": result["turn_mode"], "bound": result["bound"], "turn_state": result["turn_state"],
                    "items": [{k: v for k, v in row.items() if k in
                               ("version", "status", "type", "content", "sources", "more_sources")}
                              for row in result["items"]]}
        if method in COGNITION_FIELDS:
            result = await request(self.state, method, owner_id=status["owner_id"], **scope, **fields)
            return result if bound() else {"error": "stale_binding"}
        if method in ASSISTED_FIELDS or method in REFLECTION_FIELDS:
            reflection = method in REFLECTION_FIELDS
            pending_attr = "reflection_request" if reflection else "extraction_request"
            if method in ("assisted_confirm", "reflection_confirm", "reflection_defer"):
                # Bind and retire the short admission handshake independently of memory reads.
                # Core returns a durable attempt here; inference continues asynchronously.
                with self.extraction_lock:
                    if not bound():
                        return {"error": "stale_binding"}
                    key = dict(owner_id=status["owner_id"], **scope, request_key=fields["request_key"])
                    pending = getattr(self,pending_attr)
                    if pending and pending != key:
                        try:
                            previous = await request(self.state, "reflection_receipt" if reflection else "assisted_receipt", **pending)
                        except RequestRejected as exc:
                            if str(exc) != "not_found":
                                raise
                        else:
                            if previous.get("status") in ("waiting_idle", "admitted"):
                                return {"error": "busy"}
                    setattr(self,pending_attr,key)
                    try:
                        result = await request(self.state, method, owner_id=status["owner_id"], **scope, **fields)
                    except RequestRejected:
                        setattr(self,pending_attr,pending if pending == key else None)
                        raise
            else:
                result = await request(self.state, method, owner_id=status["owner_id"], **scope, **fields)
                if method in ("assisted_receipt","assisted_cancel","reflection_receipt","reflection_cancel") and result.get("status") not in ("waiting_idle", "admitted"):
                    with self.extraction_lock:
                        pending = getattr(self,pending_attr)
                        if pending and pending["request_key"] == fields["request_key"]:
                            setattr(self,pending_attr,None)
            return result if bound() else {"error": "stale_binding"}
        character = scope["character_id"]
        if method == "memory_review":
            change = fields.get("change")
            if not isinstance(change, dict) or change.get("action") not in (
                    "accept", "update", "reject", "edit", "correct", "forget"):
                return {"error": "invalid_request"}
        result = await request(self.state, method, character_id=character, **fields)
        # Evidence is loaded through its own checked, paginated route.
        if method == "memory_inspect":
            result.pop("evidence_refs", None)
        if method == "memory_search":
            for row in result["items"]:
                row.pop("evidence_refs", None)
        if method == "memory_evidence" and "candidate_id" in fields:
            # Candidate evidence pages include metadata even after revocation. Apply
            # the same current eligibility gate as the candidate detail before display.
            detail = await request(self.state, "memory_inspect", character_id=character,
                                   candidate_id=fields["candidate_id"])
            if "evidence_unavailable" in detail["blocks"]:
                return {"error": "evidence_unavailable"}
        return result if bound() else {"error": "stale_binding"}

    def memory_call(self, method, item):
        # Independent of chat I/O. A dispatched write still belongs to its original role.
        with self.memory_lock:
            try:
                return asyncio.run(self.memory(method, item))
            except RequestRejected as exc:
                return {"error": str(exc)}
            except (ProtocolError, EOFError, OSError, TimeoutError):
                return {"error": "unavailable"}

    @staticmethod
    def require_active(status):
        if status["state"] != "active" or status["character_state"] != "active":
            raise ProtocolError("archived")

    def retire_extraction(self, new_scope=None):
        with self.extraction_lock:
            if new_scope is not None:
                self.scope = new_scope
                self.generation += 1
            for attr, cancel in (("extraction_request","assisted_cancel"), ("reflection_request","reflection_cancel")):
                pending = getattr(self,attr)
                if not pending:
                    continue
                try:
                    asyncio.run(request(self.state, cancel, **pending))
                except (ProtocolError, OSError, TimeoutError, EOFError):
                    pass
                setattr(self,attr,None)

    def close(self):
        with self.lock:
            self.closed = True
        with self.conversation_lock:
            pass
        with self.service_lock:
            pass
        with self.lifecycle_lock:
            pass  # Drain the pending lifecycle receipt.
        with self.persona_lock:
            pass  # Drain the role-scoped operation before retiring its bridge.
        with self.profile_lock:
            pass  # Drain an already dispatched profile write.
        self.retire_extraction()

    def call(self, key, item):
        lock = self.lock
        if key in CONVERSATION_METHODS and key not in (RESET, RESET_PREVIEW):
            lock = self.conversation_lock
        elif key in SERVICE_METHODS:
            lock = self.service_lock
        elif key in LIFECYCLE_METHODS:
            lock = self.lifecycle_lock
        elif key in PROFILE_METHODS:
            lock = self.profile_lock
        elif key in PERSONA_FIELDS or key in SOCIAL_METHODS:
            lock = self.persona_lock
        with lock:
            if self.closed:
                return {"error": "stale_binding"}
            try:
                return asyncio.run(self.handle(key, item))
            except ProtocolError as exc:
                return {"error": str(exc)}
            except (EOFError, OSError, TimeoutError, ValueError, KeyError):
                return {"error": "unavailable"}
