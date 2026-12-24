"""Owned loopback transport to a fresh synthetic M0 Host/Core and SQLite profile.

Only explicit development routes are exposed; IOS-08 and IOS-09 require separate opt-ins. This protocol is private to the
development harness and intentionally does not impersonate the OpenAPI draft.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from contextlib import closing, suppress
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from aetheria_m0.__main__ import request as core_request
from aetheria_m0.wire import ProtocolError, RequestRejected
from .management import ConversationManagement, EXTRA_FIELDS as MANAGEMENT_FIELDS, ROUTES as MANAGEMENT_ROUTES, WRITES as MANAGEMENT_WRITES
from .context_reset import ContextReset, EXTRA_FIELDS as RESET_FIELDS, ROUTES as RESET_ROUTES, PREVIEW as RESET_PREVIEW_PATH, RESET as RESET_PATH
from .role_selection import RoleSelection, EXTRA_FIELDS as ROLE_FIELDS, ROUTES as ROLE_ROUTES
from .memory_center import ZERO as PURPOSE_TABLES, MemoryCenter, EXTRA_FIELDS as MEMORY_FIELDS, ROUTES as MEMORY_ROUTES, REVIEW as MEMORY_REVIEW
from .persona_center import PersonaCenter, EXTRA_FIELDS as PERSONA_FIELDS, ROUTES as PERSONA_ROUTES, CONTROL as PERSONA_CONTROL
from .incremental_sync import ACK as SYNC_ACK, EXTRA_FIELDS as SYNC_FIELDS, IncrementalSyncCenter, ROUTES as SYNC_ROUTES


PROTOCOL = 1
REQUEST_LIMIT = 32 * 1024
RESPONSE_LIMIT = 128 * 1024
ADMISSION_LIMIT = 4096
TEXT_LIMIT = 4_000  # M0 counts Unicode code points, not extended grapheme clusters.
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
SCOPE_INPUT = {"bridge_id", "core_generation", "character_id", "conversation_id"}
COMMON_INPUT = SCOPE_INPUT | {"operation"}
OPERATION_ROUTES = {"/ios04/submit", "/ios04/snapshot", "/ios04/cancel"}
HISTORY_ROUTES = {"/ios04/history", "/ios04/history-status"}
SEARCH_ROUTES = {"/ios04/history-search", "/ios04/history-locate"}
CONVERSATION_ROUTES = {"/ios07/conversations", "/ios07/session"}
POST_ROUTES = OPERATION_ROUTES | HISTORY_ROUTES | SEARCH_ROUTES | CONVERSATION_ROUTES | MANAGEMENT_ROUTES | RESET_ROUTES | ROLE_ROUTES | MEMORY_ROUTES | PERSONA_ROUTES | SYNC_ROUTES
CONVERSATION_CURSOR_FIELDS = {"owner_id", "character_id", "permission_version", "filter_state", "after"}
CONVERSATION_ITEM_FIELDS = {"conversation_id", "number", "state", "version", "created_at", "title", "metadata_revision"}
HISTORY_CURSOR_FIELDS = {"owner_id", "character_id", "conversation_id", "version", "lifecycle",
                         "permission", "direction", "anchor", "as_of", "signature"}
HISTORY_ITEM_FIELDS = {"seq", "operation", "turn_id", "kind", "state", "source_event_id", "message_id",
                       "content", "content_omitted"}
HISTORY_KINDS = {"user", "assistant", "tool_call", "tool_result", "terminal"}
PAGE_LIMIT = 120 * 1024
SEARCH_SCAN_ROWS = 128
SEARCH_SCAN_BYTES = 256 * 1024
SEARCH_CURSOR_FIELDS = {"protocol", "owner_id", "character_id", "conversation_id", "permission", "lifecycle",
                        "speaker", "query_hash", "order", "as_of", "upper", "offset", "signature"}
SEARCH_TARGET_FIELDS = {"protocol", "owner_id", "character_id", "conversation_id", "permission", "lifecycle",
                        "seq", "message_id", "operation", "turn_id", "query", "as_of", "signature"}
SEARCH_ITEM_FIELDS = {"seq", "message_id", "operation", "turn_id", "conversation_id", "kind", "occurred_at",
                      "title", "number", "state", "lifecycle", "target", "summary"}
SAFE_ERRORS = {
    "invalid_request": 400, "not_found": 404, "id_conflict": 409,
    "queue_full": 409, "archived": 409, "stale_owner": 409, "invalid_cursor": 409, "version_conflict": 409,
    "persistence_failed": 503, "unavailable": 503, "stopping": 503,
}


class BridgeError(RuntimeError):
    """A stable code, without paths, draft text, credentials or Core diagnostics."""

    def __init__(self, code: str, status: int = 503):
        super().__init__(code)
        self.code, self.status = code, status


def _encoded(value) -> bytes:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_key")
        result[key] = value
    return result


def _digest(value: str | None) -> str | None:
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if value is not None else None


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class CoreBridge:
    """A synchronous context manager for the formal iOS runner.

    A caller supplies only an evidence directory, never an existing Core profile.
    The private short state path is generated by this class. ``audit()`` returns
    redacted request and actual SQLite evidence, including after ``close()``.
    """

    def __init__(self, *, output_directory: Path, drop_submit_response: bool = False,
                 multi_conversation: bool = False, conversation_management: bool = False,
                 drop_management_response: bool = False, context_reset: bool = False,
                 drop_reset_response: bool = False, role_selection: bool = False,
                 memory_center: bool = False, drop_memory_response: bool = False,
                 persona_center: bool = False, drop_persona_response: bool = False,
                 incremental_sync: bool = False, drop_sync_response: bool = False):
        if (type(drop_submit_response) is not bool or type(multi_conversation) is not bool
                or type(incremental_sync) is not bool or type(drop_sync_response) is not bool
                or (drop_sync_response and not incremental_sync)
                or type(conversation_management) is not bool or type(drop_management_response) is not bool
                or type(context_reset) is not bool or type(drop_reset_response) is not bool
                or (conversation_management and not multi_conversation)
                or type(role_selection) is not bool or (role_selection and not multi_conversation)
                or type(memory_center) is not bool or (memory_center and not role_selection)
                or type(persona_center) is not bool or (persona_center and not role_selection)
                or type(drop_persona_response) is not bool or (drop_persona_response and not persona_center)
                or type(drop_memory_response) is not bool or (drop_memory_response and not memory_center)
                or (context_reset and not multi_conversation)
                or (drop_management_response and not conversation_management)
                or (drop_reset_response and not context_reset)):
            raise BridgeError("invalid_fixture", 400)
        self.output_directory = Path(output_directory).resolve()
        if self.output_directory == ROOT or ROOT in self.output_directory.parents:
            raise BridgeError("evidence_must_be_outside_checkout", 400)
        self.bridge_id = uuid.uuid4().hex
        self._token = secrets.token_urlsafe(32)
        self._drop_submit_response = drop_submit_response
        self._multi_conversation = multi_conversation
        self._management = ConversationManagement(self, BridgeError) if conversation_management else None
        self._drop_management_response = drop_management_response
        self._management_dropped = False
        self._context_reset = ContextReset(self, BridgeError) if context_reset else None
        self._roles = RoleSelection(self, BridgeError) if role_selection else None
        self._memory = MemoryCenter(self, BridgeError) if memory_center else None
        self._persona = PersonaCenter(self, BridgeError) if persona_center else None
        self._drop_persona_response = drop_persona_response
        self._persona_dropped = False
        self._sync = IncrementalSyncCenter(self, BridgeError) if incremental_sync else None
        self._drop_sync_response = drop_sync_response
        self._sync_dropped = False
        self._drop_memory_response = drop_memory_response
        self._memory_dropped = False
        self._drop_reset_response = drop_reset_response
        self._reset_dropped = False
        self._dropped = False
        self._temporary = None
        self._state = None
        self._proc = None
        self._stderr = None
        self._server = None
        self._thread = None
        self._port = None
        self._lock = threading.RLock()
        self._requests = []
        self._history_reads = []
        self._search_reads = []
        self._location_reads = []
        self._conversation_reads = []
        self._selection_reads = []
        # Only the live owned fixture keeps query/summary text. Public audits
        # contain their hashes and identities; neither signed object is logged.
        self._search_queries = {}
        self._search_summaries = []
        self._admissions = []
        self._request_counts = Counter()
        self._core_pids = set()
        self._generations = set()
        self._scope = {}
        self._display_name = "IOS-04 Synthetic"
        self._started = None
        self._closed = False
        self._final_audit = None
        self._slots = threading.BoundedSemaphore(12)

    def __enter__(self):
        return self.start()

    def __exit__(self, *_args):
        self.close()

    def start(self):
        if self._started is not None or self._closed:
            raise BridgeError("bridge_already_started", 409)
        self.output_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._started = time.monotonic()
        try:
            self._temporary = tempfile.TemporaryDirectory(prefix="ios04-")
            self._state = Path(self._temporary.name)
            os.chmod(self._state, 0o700)
            if len(os.fsencode(self._state / "host.sock")) > 103:
                raise BridgeError("temporary_socket_path_too_long", 400)
            # Fail distinctly when the execution environment forbids Unix
            # sockets. Do not replace the Host's actual IPC with a fake/TCP path.
            probe = self._state / "probe.sock"
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
                    channel.bind(str(probe))
            except OSError as exc:
                raise BridgeError(f"unix_socket_unavailable_errno_{exc.errno}") from None
            finally:
                probe.unlink(missing_ok=True)
            self._stderr = (self.output_directory / "host.log").open("wb")
            os.chmod(self.output_directory / "host.log", 0o600)
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "AETHERIA_HOST_PARENT_PIPE": "1"}
            self._proc = subprocess.Popen(
                [sys.executable, "-B", "-m", "aetheria_m0", "--state", str(self._state),
                 "start", "--adapter", "mock"],
                cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=self._stderr, start_new_session=True,
            )
            deadline = time.monotonic() + 12
            while True:
                try:
                    self._status()
                    break
                except BridgeError:
                    if self._proc.poll() is not None or time.monotonic() >= deadline:
                        raise BridgeError("core_start_failed") from None
                    time.sleep(0.04)
            owner = self._rpc("owner")
            character = self._rpc("character_create", profile={"display_name": self._display_name})
            conversation = self._rpc("conversation_create", character_id=character["character_id"])
            self._scope = {key: conversation[key] for key in ("owner_id", "character_id", "conversation_id")}
            if owner["owner_id"] != self._scope["owner_id"]:
                raise BridgeError("core_identity_mismatch")
            self.resume_http()
            return self
        except BaseException:
            self.close()
            raise

    def launch_configuration(self):
        if self._port is None or self._closed:
            raise BridgeError("bridge_unavailable")
        return {"base_url": f"http://127.0.0.1:{self._port}", "token": self._token,
                "bridge_id": self.bridge_id}

    def _rpc(self, method, **fields):
        if self._proc is None or self._proc.poll() is not None:
            raise BridgeError("core_unavailable")
        try:
            return asyncio.run(core_request(self._state, method, **fields))
        except RequestRejected as exc:
            code = str(exc)
            safe = SAFE_ERRORS
            if method in {"memory_candidates", "memory_inspect", "memory_search", "memory_evidence",
                          "memory_review", "memory_review_guarded", "memory_review_outcome"}:
                safe = {**SAFE_ERRORS, **{k: 409 for k in ("review_closed", "evidence_unavailable", "sensitive",
                        "subject_unresolved", "proposal_unverified", "memory_conflict", "memory_permission_changed")}}
            if method in {"persona_control_stamp", "persona_control_guarded", "persona_control_outcome",
                          "persona_get", "persona_versions", "persona_candidates", "persona_inspect"}:
                safe = {**SAFE_ERRORS, **{k: 409 for k in ("review_closed", "evidence_unavailable", "field_locked",
                        "field_read_only", "proposal_unverified", "persona_permission_changed")}}
            raise BridgeError(code if code in safe else "core_rejected", safe.get(code, 502)) from None
        except (OSError, EOFError, TimeoutError, ProtocolError):
            raise BridgeError("core_unavailable") from None

    def _status(self):
        row = self._rpc("status")
        generation = row.get("generation")
        if (row.get("host_pid") != self._proc.pid or row.get("adapter") != "mock"
                or row.get("runtime") != "ready" or not isinstance(generation, str)
                or not IDENTIFIER.fullmatch(generation) or type(row.get("core_pid")) is not int):
            raise BridgeError("core_unavailable")
        self._core_pids.add(row["core_pid"])
        self._generations.add(generation)
        return row

    def _envelope(self, generation, scope=None):
        return {"protocol": PROTOCOL, "bridge_id": self.bridge_id,
                "core_generation": generation, **(self._scope if scope is None else scope)}

    def _request_scope(self, value):
        # Every validated request carries its own immutable target. The Owner
        # is injected by the owned bridge, never selected by the client.
        return {**self._scope, "character_id": value["character_id"], "conversation_id": value["conversation_id"]}

    def _check_body(self, path, value):
        if ((path in CONVERSATION_ROUTES and not self._multi_conversation)
                or (path in MANAGEMENT_ROUTES and self._management is None)
                or (path in RESET_ROUTES and self._context_reset is None)
                or (path in ROLE_ROUTES and self._roles is None)
                or (path in MEMORY_ROUTES and self._memory is None)
                or (path in PERSONA_ROUTES and self._persona is None)
                or (path in SYNC_ROUTES and self._sync is None)):
            raise BridgeError("not_found", 404)
        identifiers = SCOPE_INPUT if path in HISTORY_ROUTES | SEARCH_ROUTES | CONVERSATION_ROUTES | MANAGEMENT_ROUTES | RESET_ROUTES | ROLE_ROUTES | MEMORY_ROUTES | PERSONA_ROUTES | SYNC_ROUTES else COMMON_INPUT
        if path == "/ios07/session":
            identifiers = SCOPE_INPUT - {"core_generation"}
        expected = identifiers | ({"text"} if path == "/ios04/submit" else set())
        if path in MANAGEMENT_ROUTES:
            expected |= MANAGEMENT_FIELDS[path]
        elif path in RESET_ROUTES:
            expected |= RESET_FIELDS[path]
        elif path in ROLE_ROUTES:
            expected |= ROLE_FIELDS[path]
        elif path in MEMORY_ROUTES:
            expected |= MEMORY_FIELDS[path]
        elif path in PERSONA_ROUTES:
            expected |= PERSONA_FIELDS[path]
        elif path in SYNC_ROUTES:
            expected |= SYNC_FIELDS[path]
        elif path in ("/ios04/history", "/ios07/conversations"):
            expected |= {"cursor"}
        elif path == "/ios04/history-search":
            expected |= {"query", "speaker", "cursor"}
        elif path == "/ios04/history-locate":
            expected |= {"target", "cursor"}
        if not isinstance(value, dict) or value.keys() != expected:
            raise BridgeError("invalid_request", 400)
        if not all(isinstance(value[k], str) and IDENTIFIER.fullmatch(value[k]) for k in identifiers):
            raise BridgeError("invalid_request", 400)
        if value["bridge_id"] != self.bridge_id:
            raise BridgeError("scope_mismatch", 403)
        scope = self._request_scope(value)
        if self._roles is not None:
            # Even IOS-07 reconnect must use a previously verified exact tuple.
            # Only IOS-10 selection can add another target, never a directory read.
            if not self._roles.permits(scope):
                raise BridgeError("scope_mismatch", 403)
        elif (scope["character_id"] != self._scope["character_id"]
              or (not self._multi_conversation and scope["conversation_id"] != self._scope["conversation_id"])):
            raise BridgeError("scope_mismatch", 403)
        if path in ROLE_ROUTES:
            self._roles.check(path, value)
        if path in MEMORY_ROUTES:
            self._memory.check(path, value)
        if path in PERSONA_ROUTES:
            self._persona.check(path, value)
        if path in SYNC_ROUTES:
            self._sync.check(path, value)
        if path in MANAGEMENT_ROUTES:
            self._management.check(path, value)
        if path in RESET_ROUTES:
            self._context_reset.check(path, value)
        if path == "/ios04/submit":
            text = value["text"]
            if not isinstance(text, str) or not text.strip() or len(text) > TEXT_LIMIT:
                raise BridgeError("invalid_request", 400)
            try:
                text.encode("utf-8")
            except UnicodeEncodeError:
                raise BridgeError("invalid_request", 400) from None
        if path == "/ios07/conversations" and not self._valid_conversation_cursor(value["cursor"], scope=scope):
            raise BridgeError("invalid_cursor", 409)
        if path == "/ios04/history" and not self._valid_cursor(value["cursor"], scope):
            raise BridgeError("invalid_cursor", 409)
        if path == "/ios04/history-search":
            query = self._query(value["query"])
            if value["speaker"] not in ("all", "user", "assistant"):
                raise BridgeError("invalid_request", 400)
            if not self._valid_search_cursor(value["cursor"], query, value["speaker"], scope):
                raise BridgeError("invalid_cursor", 409)
        elif path == "/ios04/history-locate":
            target, cursor = value["target"], value["cursor"]
            if (not self._valid_target(target, scope=scope) or not self._valid_cursor(cursor, scope)
                    or (cursor is not None and (cursor["as_of"] > target["as_of"]
                        or any(cursor[k] != target[k] for k in ("permission", "lifecycle"))))):
                raise BridgeError("invalid_cursor", 409)

    @staticmethod
    def _integer(value, minimum=0):
        return type(value) is int and minimum <= value < 2 ** 63

    @staticmethod
    def _query(value):
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 128:
            raise BridgeError("invalid_request", 400)
        query = value.strip()
        try:
            query.encode("utf-8")
        except UnicodeEncodeError:
            raise BridgeError("invalid_request", 400) from None
        return query

    @staticmethod
    def _signature(value):
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    def _valid_conversation_cursor(self, cursor, permission=None, *, filter_state="active", scope=None):
        scope = self._scope if scope is None else scope
        if cursor is None:
            return True
        return (isinstance(cursor, dict) and cursor.keys() == CONVERSATION_CURSOR_FIELDS
                and cursor.get("owner_id") == scope["owner_id"]
                and cursor.get("character_id") == scope["character_id"]
                and cursor.get("filter_state") == filter_state
                and self._integer(cursor.get("permission_version"), 1)
                and (permission is None or cursor["permission_version"] == permission)
                and isinstance(cursor.get("after"), str) and len(cursor["after"]) <= 64
                and IDENTIFIER.fullmatch(cursor["after"]) is not None)

    @staticmethod
    def _valid_conversation_title(value):
        return value is None or (isinstance(value, str) and 1 <= len(value) <= 80
                                and value.strip(" \t\r\n\u3000") == value
                                and not any(ord(ch) < 32 or 127 <= ord(ch) <= 159
                                            or ch in "\u2028\u2029" or 0xD800 <= ord(ch) <= 0xDFFF for ch in value))

    def _conversation_capability(self):
        owner = self._rpc("owner")
        if not isinstance(owner, dict) or owner.get("owner_id") != self._scope["owner_id"]:
            raise BridgeError("core_identity_mismatch", 502)
        if type(owner.get("conversation_manager")) is not int or owner["conversation_manager"] != 1:
            raise BridgeError("unsupported_conversation_manager", 409)

    def _conversation_parent(self, scope=None):
        scope = self._scope if scope is None else scope
        parent = self._rpc("character_get", character_id=scope["character_id"])
        if (not isinstance(parent, dict)
                or any(parent.get(k) != scope[k] for k in ("owner_id", "character_id"))):
            raise BridgeError("core_identity_mismatch", 502)
        if (not self._integer(parent.get("permission_version"), 1)
                or not isinstance(parent.get("display_name"), str) or not parent["display_name"]
                or parent.get("state") not in ("active", "archived")):
            raise BridgeError("invalid_core_conversation", 502)
        try:
            if len(parent["display_name"].encode("utf-8")) > 1_024:
                raise BridgeError("invalid_core_conversation", 502)
        except UnicodeEncodeError:
            raise BridgeError("invalid_core_conversation", 502) from None
        if parent["state"] != "active":
            raise BridgeError("archived", 409)
        return parent

    def _conversation_target(self, scope, *, require_active=True):
        parent = self._conversation_parent(scope)
        target = self._rpc("conversation_manage_get", **scope)
        if not isinstance(target, dict) or any(target.get(k) != v for k, v in scope.items()):
            raise BridgeError("core_identity_mismatch", 502)
        if (any(not self._integer(target.get(k), 1) for k in ("number", "version", "metadata_revision", "created_at"))
                or target.get("state") not in ("active", "archived")
                or target.get("character_state") not in ("active", "archived")):
            raise BridgeError("invalid_core_conversation", 502)
        if target["character_state"] != "active" or (require_active and target["state"] != "active"):
            raise BridgeError("archived", 409)
        current = self._conversation_parent(scope)
        if current["permission_version"] != parent["permission_version"]:
            raise BridgeError("invalid_cursor", 409)
        return target, current

    def _conversations(self, scope, cursor, *, filter_state="active"):
        self._conversation_capability()
        _, parent = self._conversation_target(scope, require_active=False)
        return self._conversation_page(scope, cursor, parent, filter_state=filter_state)

    def _conversation_page(self, scope, cursor, parent, *, filter_state="active"):
        if filter_state not in ("active", "archived") or not self._valid_conversation_cursor(cursor, parent["permission_version"], filter_state=filter_state, scope=scope):
            raise BridgeError("invalid_cursor", 409)
        page = self._rpc("conversation_manage_list", owner_id=scope["owner_id"],
                         character_id=scope["character_id"], filter_state=filter_state, cursor=cursor, start_at=None)
        current = self._conversation_parent(scope)
        if current["permission_version"] != parent["permission_version"]:
            raise BridgeError("invalid_cursor", 409)
        expected_parent = {key: current[key] for key in ("display_name", "state", "permission_version")}
        if (not isinstance(page, dict) or page.keys() != {"parent", "items", "next_cursor"}
                or page.get("parent") != expected_parent
                or not self._integer(page["parent"].get("permission_version"), 1)
                or not isinstance(page.get("items"), list)
                or len(page["items"]) > 16):
            raise BridgeError("invalid_core_conversation", 502)
        previous = "" if cursor is None else cursor["after"]
        numbers = set()
        for item in page["items"]:
            if (not isinstance(item, dict) or item.keys() != CONVERSATION_ITEM_FIELDS
                    or not isinstance(item.get("conversation_id"), str) or not IDENTIFIER.fullmatch(item["conversation_id"])
                    or item["conversation_id"] <= previous or item.get("state") != filter_state
                    or any(not self._integer(item.get(k), 1) for k in ("number", "version", "created_at", "metadata_revision"))
                    or item["number"] in numbers
                    or not self._valid_conversation_title(item["title"])):
                raise BridgeError("invalid_core_conversation", 502)
            if item["title"] is not None:
                try:
                    item["title"].encode("utf-8")
                except UnicodeEncodeError:
                    raise BridgeError("invalid_core_conversation", 502) from None
            numbers.add(item["number"])
            previous = item["conversation_id"]
        following = page["next_cursor"]
        if (not self._valid_conversation_cursor(following, current["permission_version"], filter_state=filter_state, scope=scope)
                or (following is not None and (len(page["items"]) != 16 or following["after"] != previous))):
            raise BridgeError("invalid_core_conversation", 502)
        if len(_encoded(page)) > PAGE_LIMIT:
            raise BridgeError("response_too_large", 502)
        return page

    def _record_conversation(self, path, generation, value, result, selection=None):
        record = {"route": path, "bridge_id": self.bridge_id, "core_generation": generation,
                  **{key: result[key] for key in self._scope}}
        if path == "/ios07/conversations":
            if len(self._conversation_reads) >= 4096:
                return
            page = result["conversations"]
            record.update(request_cursor=None if value["cursor"] is None else dict(value["cursor"]),
                          next_cursor=None if page["next_cursor"] is None else dict(page["next_cursor"]),
                          parent={**{k: page["parent"][k] for k in ("state", "permission_version")},
                                  "display_name_sha256": _digest(page["parent"]["display_name"])},
                          items=[{**{k: item[k] for k in CONVERSATION_ITEM_FIELDS - {"title"}},
                                  "title_sha256": _digest(item["title"])} for item in page["items"]])
            self._conversation_reads.append(record)
        elif len(self._selection_reads) < 4096:
            record.update(selection or {})
            record["display_name_sha256"] = _digest(result["display_name"])
            self._selection_reads.append(record)

    def _valid_search_cursor(self, cursor, query, speaker, scope=None):
        scope = self._scope if scope is None else scope
        if cursor is None:
            return True
        return (isinstance(cursor, dict) and cursor.keys() == SEARCH_CURSOR_FIELDS
                and all(cursor.get(k) == v for k, v in scope.items())
                and cursor.get("protocol") == "literal-v1" and cursor.get("order") == "seq_desc"
                and cursor.get("speaker") == speaker and cursor.get("query_hash") == _digest(query)
                and self._integer(cursor.get("permission"), 1) and self._integer(cursor.get("lifecycle"), 1)
                and self._integer(cursor.get("as_of"), 1) and self._integer(cursor.get("upper"), 1)
                and cursor["upper"] <= cursor["as_of"] and self._integer(cursor.get("offset"))
                and self._signature(cursor.get("signature")))

    def _valid_target(self, target, query=None, scope=None):
        scope = self._scope if scope is None else scope
        if (not isinstance(target, dict) or target.keys() != SEARCH_TARGET_FIELDS
                or any(target.get(k) != v for k, v in scope.items())
                or target.get("protocol") != "locate-v1"
                or not self._integer(target.get("permission"), 1) or not self._integer(target.get("lifecycle"), 1)
                or not self._integer(target.get("seq"), 1) or not self._integer(target.get("as_of"), 1)
                or target["seq"] > target["as_of"]
                or any(not isinstance(target.get(k), str) or not IDENTIFIER.fullmatch(target[k])
                       for k in ("message_id", "operation", "turn_id"))
                or not self._signature(target.get("signature"))):
            return False
        try:
            canonical = self._query(target["query"])
        except BridgeError:
            return False
        return canonical == target["query"] and (query is None or canonical == query)

    def _valid_cursor(self, cursor, scope=None):
        scope = self._scope if scope is None else scope
        if cursor is None:
            return True
        return (isinstance(cursor, dict) and cursor.keys() == HISTORY_CURSOR_FIELDS
                and all(cursor.get(k) == v for k, v in scope.items())
                and type(cursor.get("version")) is int and cursor["version"] == 1
                and self._integer(cursor.get("lifecycle"), 1)
                and self._integer(cursor.get("permission"), 1)
                and cursor.get("direction") in ("older", "newer")
                and self._integer(cursor.get("anchor"), 1) and self._integer(cursor.get("as_of"), 1)
                and cursor["anchor"] <= cursor["as_of"]
                and isinstance(cursor.get("signature"), str)
                and re.fullmatch(r"[0-9a-f]{64}", cursor["signature"]) is not None)

    def _history(self, cursor, scope=None):
        scope = self._scope if scope is None else scope
        # The owner is owned by this fixture, never accepted from HTTP input.
        row = self._rpc("conversation_history_window", **scope, cursor=cursor)
        return self._checked_history_page(row, scope)

    def _checked_history_page(self, row, scope=None):
        scope = self._scope if scope is None else scope
        expected = set(scope) | {"version", "lifecycle", "permission", "as_of", "items", "older", "newer"}
        if (not isinstance(row, dict) or row.keys() != expected
                or any(row.get(k) != v for k, v in scope.items())):
            raise BridgeError("core_identity_mismatch", 502)
        if (type(row["version"]) is not int or row["version"] != 1
                or not self._integer(row["lifecycle"], 1) or not self._integer(row["permission"], 1)
                or not self._integer(row["as_of"]) or not isinstance(row["items"], list)
                or len(row["items"]) > 20):
            raise BridgeError("invalid_core_history", 502)
        previous = 0
        for item in row["items"]:
            if (not isinstance(item, dict) or item.keys() != HISTORY_ITEM_FIELDS
                    or not self._integer(item["seq"], 1) or not previous < item["seq"] <= row["as_of"]
                    or any(not isinstance(item[k], str) or not IDENTIFIER.fullmatch(item[k])
                           for k in ("operation", "turn_id"))
                    or not isinstance(item["kind"], str) or item["kind"] not in HISTORY_KINDS
                    or any(item[k] is not None and (not isinstance(item[k], str) or not IDENTIFIER.fullmatch(item[k]))
                           for k in ("source_event_id", "message_id", "state"))
                    or (item["content"] is not None and not isinstance(item["content"], str))
                    or type(item["content_omitted"]) is not int or item["content_omitted"] not in (0, 1)
                    or (item["content_omitted"] == 1 and item["content"] is not None)):
                raise BridgeError("invalid_core_history", 502)
            if item["content"] is not None:
                try:
                    item["content"].encode("utf-8")
                except UnicodeEncodeError:
                    raise BridgeError("invalid_core_history", 502) from None
            previous = item["seq"]
        for direction in ("older", "newer"):
            continuation = row[direction]
            if (not self._valid_cursor(continuation, scope)
                    or (continuation is not None and (continuation["direction"] != direction
                        or any(continuation[k] != row[k] for k in ("version", "lifecycle", "permission", "as_of"))
                        or not row["items"]
                        or continuation["anchor"] != row["items"][0 if direction == "older" else -1]["seq"]))):
                raise BridgeError("invalid_core_history", 502)
        return row

    def _search_capability(self):
        owner = self._rpc("owner")
        if not isinstance(owner, dict) or owner.get("owner_id") != self._scope["owner_id"]:
            raise BridgeError("core_identity_mismatch", 502)
        if type(owner.get("history_search")) is not int or owner["history_search"] != 1:
            raise BridgeError("unsupported_history_search", 409)

    @staticmethod
    def _cursor_advances(previous, following):
        return (following["upper"] < previous["upper"]
                or (following["upper"] == previous["upper"] and following["offset"] > previous["offset"]))

    def _search(self, value, scope=None):
        scope = self._scope if scope is None else scope
        self._search_capability()
        query, speaker, cursor = self._query(value["query"]), value["speaker"], value["cursor"]
        row = self._rpc("conversation_search", **scope, query=query, speaker=speaker, cursor=cursor)
        if (not isinstance(row, dict) or row.keys() != {"items", "next_cursor", "as_of", "scanned", "scanned_bytes"}
                or not self._integer(row.get("as_of")) or not self._integer(row.get("scanned"))
                or row["scanned"] > SEARCH_SCAN_ROWS or not self._integer(row.get("scanned_bytes"))
                or row["scanned_bytes"] > SEARCH_SCAN_BYTES or not isinstance(row.get("items"), list)
                or len(row["items"]) > 20 or len(row["items"]) > row["scanned"]
                or (row["as_of"] == 0 and (row["items"] or row["next_cursor"] is not None
                    or row["scanned"] != 0 or row["scanned_bytes"] != 0))
                or (row["scanned"] == 0 and row["scanned_bytes"] != 0)
                or (row["items"] and row["scanned_bytes"] == 0)
                or (row["next_cursor"] is not None and row["scanned"] == 0)
                or (cursor is not None and row["as_of"] != cursor["as_of"])):
            raise BridgeError("invalid_core_search", 502)
        if len(_encoded(row)) > PAGE_LIMIT:
            raise BridgeError("response_too_large", 502)
        previous = row["as_of"] + 1
        seen_messages = set()
        turns = {}
        permission = lifecycle = number = state = None
        for item in row["items"]:
            if (not isinstance(item, dict) or item.keys() != SEARCH_ITEM_FIELDS
                    or not self._integer(item.get("seq"), 1) or not item["seq"] < previous
                    or item["conversation_id"] != scope["conversation_id"]
                    or any(not isinstance(item.get(k), str) or not IDENTIFIER.fullmatch(item[k])
                           for k in ("message_id", "operation", "turn_id"))
                    or item["message_id"] in seen_messages or item["kind"] not in ("user", "assistant")
                    or speaker not in ("all", item["kind"])
                    or (item["occurred_at"] is not None and not self._integer(item["occurred_at"], 1))
                    or (item["title"] is not None and (not isinstance(item["title"], str) or len(item["title"]) > 80))
                    or not self._integer(item["number"], 1) or item["state"] not in ("active", "archived")
                    or not self._integer(item["lifecycle"], 1) or not isinstance(item["summary"], str)
                    or not self._valid_target(item["target"], query, scope)
                    or any(item["target"][k] != item[k] for k in
                           ("seq", "message_id", "operation", "turn_id", "conversation_id", "lifecycle"))
                    or item["target"]["as_of"] != row["as_of"]
                    or (item["operation"] in turns and turns[item["operation"]] != item["turn_id"])
                    or (cursor is not None and (item["seq"] > cursor["upper"]
                        or any(item["target"][k] != cursor[k] for k in ("permission", "lifecycle"))))):
                raise BridgeError("invalid_core_search", 502)
            try:
                summary = item["summary"].encode("utf-8")
                if item["title"] is not None:
                    item["title"].encode("utf-8")
            except UnicodeEncodeError:
                raise BridgeError("invalid_core_search", 502) from None
            if query.encode("utf-8") not in summary or len(summary) > len(query.encode("utf-8")) + 102:
                raise BridgeError("invalid_core_search", 502)
            if permission is not None and (item["target"]["permission"], item["lifecycle"], item["number"], item["state"]) != (permission, lifecycle, number, state):
                raise BridgeError("invalid_core_search", 502)
            permission, lifecycle = item["target"]["permission"], item["lifecycle"]
            number, state = item["number"], item["state"]
            seen_messages.add(item["message_id"])
            turns[item["operation"]] = item["turn_id"]
            previous = item["seq"]
        following = row["next_cursor"]
        if (not self._valid_search_cursor(following, query, speaker, scope)
                or (following is not None and (following["as_of"] != row["as_of"]
                    or (cursor is not None and not self._cursor_advances(cursor, following))
                    or (row["items"] and (following["upper"] >= row["items"][-1]["seq"]
                        or (following["permission"], following["lifecycle"]) != (permission, lifecycle)))
                    or (cursor is not None and any(following[k] != cursor[k] for k in ("permission", "lifecycle")))))):
            raise BridgeError("invalid_core_search", 502)
        return {"query": query, "speaker": speaker, "search": row}

    def _locate(self, value, scope=None):
        scope = self._scope if scope is None else scope
        self._search_capability()
        target, cursor = value["target"], value["cursor"]
        row = self._rpc("conversation_locate", **scope, target=target, cursor=cursor)
        if (not isinstance(row, dict) or row.keys() != {"page", "state", "character_state"}
                or row.get("state") not in ("active", "archived")
                or row.get("character_state") not in ("active", "archived")):
            raise BridgeError("invalid_core_location", 502)
        page = self._checked_history_page(row["page"], scope)
        if len(_encoded(page)) > PAGE_LIMIT:
            raise BridgeError("response_too_large", 502)
        if (not target["seq"] <= page["as_of"] <= target["as_of"]
                or any(page[k] != target[k] for k in ("permission", "lifecycle"))):
            raise BridgeError("invalid_core_location", 502)
        if cursor is None:
            matches = [item for item in page["items"] if item["seq"] == target["seq"]]
            if (len(matches) != 1 or matches[0]["kind"] not in ("user", "assistant")
                    or any(matches[0][k] != target[k] for k in ("message_id", "operation", "turn_id"))
                    or (not matches[0]["content_omitted"] and (matches[0]["content"] is None
                        or target["query"].encode("utf-8") not in matches[0]["content"].encode("utf-8")))):
                raise BridgeError("invalid_core_location", 502)
        elif (not page["items"] or any(page[k] != cursor[k] for k in ("version", "permission", "lifecycle", "as_of"))
                or not all(item["seq"] < cursor["anchor"] if cursor["direction"] == "older"
                           else item["seq"] > cursor["anchor"] for item in page["items"])):
            raise BridgeError("invalid_core_location", 502)
        return row

    def _history_status(self, scope=None):
        scope = self._scope if scope is None else scope
        row = self._rpc("conversation_status", **scope)
        if not isinstance(row, dict) or any(row.get(k) != v for k, v in scope.items()):
            raise BridgeError("core_identity_mismatch", 502)
        if (type(row.get("history_window")) is not int or row["history_window"] != 1
                or not self._integer(row.get("history_seq")) or not self._integer(row.get("version"), 1)):
            raise BridgeError("invalid_core_history", 502)
        return {"history_seq": row["history_seq"], "lifecycle": row["version"]}

    def _record_history(self, path, generation, result):
        if len(self._history_reads) >= 4096:
            return
        entry = {"route": path, "bridge_id": self.bridge_id, "core_generation": generation,
                 **{key: result[key] for key in self._scope}}
        if path == "/ios04/history-status":
            entry.update(result["history_status"])
        else:
            history = result["history"]
            entry.update({k: history[k] for k in ("version", "lifecycle", "permission", "as_of")})
            entry.update(has_older=history["older"] is not None, has_newer=history["newer"] is not None)
            entry["items"] = [{**{k: item[k] for k in HISTORY_ITEM_FIELDS - {"content"}},
                               "content_sha256": _digest(item["content"])} for item in history["items"]]
        self._history_reads.append(entry)

    @staticmethod
    def _cursor_position(cursor, *, search=False):
        if cursor is None:
            return None
        keys = ("as_of", "upper", "offset") if search else ("direction", "anchor", "as_of")
        return {key: cursor[key] for key in keys}

    @staticmethod
    def _target_receipt(target):
        return {**{key: target[key] for key in SEARCH_TARGET_FIELDS - {"query", "signature"}},
                "query_sha256": _digest(target["query"])}

    @staticmethod
    def _page_receipt(page):
        return {**{key: page[key] for key in
                   ("owner_id", "character_id", "conversation_id", "version", "lifecycle", "permission", "as_of")},
                "has_older": page["older"] is not None, "has_newer": page["newer"] is not None,
                "items": [{**{key: item[key] for key in HISTORY_ITEM_FIELDS - {"content"}},
                           "content_sha256": _digest(item["content"])} for item in page["items"]]}

    def _record_search(self, path, generation, value, result):
        entry = {"route": path, "bridge_id": self.bridge_id, "core_generation": generation,
                 **{key: result[key] for key in self._scope}}
        if path == "/ios04/history-search":
            if len(self._search_reads) >= 4096:
                return
            query, page = result["query"], result["search"]
            query_hash = _digest(query)
            self._search_queries[query_hash] = query
            entry.update(query_sha256=query_hash, speaker=result["speaker"],
                         **{key: page[key] for key in ("as_of", "scanned", "scanned_bytes")},
                         request_cursor=self._cursor_position(value["cursor"], search=True),
                         next_cursor=self._cursor_position(page["next_cursor"], search=True))
            entry["items"] = [{**{key: item[key] for key in SEARCH_ITEM_FIELDS - {"title", "summary", "target"}},
                               "title_sha256": _digest(item["title"]), "summary_sha256": _digest(item["summary"]),
                               "target": self._target_receipt(item["target"])} for item in page["items"]]
            self._search_summaries.append([item["summary"] for item in page["items"]])
            self._search_reads.append(entry)
        else:
            if len(self._location_reads) >= 4096:
                return
            location = result["location"]
            self._search_queries[_digest(value["target"]["query"])] = value["target"]["query"]
            entry.update(query_sha256=_digest(value["target"]["query"]),
                         target=self._target_receipt(value["target"]),
                         request_cursor=self._cursor_position(value["cursor"]),
                         state=location["state"], character_state=location["character_state"],
                         page=self._page_receipt(location["page"]))
            self._location_reads.append(entry)

    def _operation(self, operation, generation, scope=None):
        scope = self._scope if scope is None else scope
        fields = {"character_id": scope["character_id"],
                  "conversation_id": scope["conversation_id"], "operation": operation}
        row = self._rpc("get", **fields)
        if any(row.get(k) != v for k, v in scope.items()) or row.get("id") != operation:
            raise BridgeError("core_identity_mismatch", 502)
        prefix = None
        if row["turn_state"] == "running":
            current = self._rpc("stream_prefix", **fields, turn_id=row["turn_id"])
            if (current.get("operation") != operation or current.get("turn_id") != row["turn_id"]
                    or current.get("generation") != generation):
                raise BridgeError("stale_core", 409)
            prefix = current["prefix"]
        # The Core may settle between the read and prefix calls.
        row = self._rpc("get", **fields)
        if any(row.get(k) != v for k, v in scope.items()) or row.get("id") != operation:
            raise BridgeError("core_identity_mismatch", 502)
        if row["turn_state"] != "running":
            prefix = None
        projection = {key: row[key] for key in ("id", "turn_id", "turn_state", "response", "effect_state")}
        return {"operation": projection, "prefix": prefix}

    def _record(self, path, status, value=None, *, admitted=False, dropped=False):
        self._request_counts[f"{path}:{status}"] += 1
        entry = {"route": path, "status": status, "admitted": admitted, "response_dropped": dropped}
        if self._multi_conversation and isinstance(value, dict):
            entry.update({key: value[key] for key in SCOPE_INPUT if isinstance(value.get(key), str)
                          and IDENTIFIER.fullmatch(value[key])})
            entry["owner_id"] = self._scope["owner_id"]
        if isinstance(value, dict) and isinstance(value.get("operation"), str) and IDENTIFIER.fullmatch(value["operation"]):
            entry["operation"] = value["operation"]
        if isinstance(value, dict) and isinstance(value.get("text"), str):
            with suppress(UnicodeEncodeError):
                entry["text_sha256"] = _digest(value["text"])
        if len(self._requests) < 4096:
            self._requests.append(entry)

    def _handle(self, path, value):
        with self._lock:
            if self._closed or time.monotonic() - self._started > 3600:
                raise BridgeError("bridge_unavailable")
            if path != "/ios04/session":
                self._check_body(path, value)
            if path == "/ios04/submit" and len(self._admissions) >= ADMISSION_LIMIT:
                # Refuse before any Core call; admitted identities are never
                # dropped from the evidence to make room for a later submit.
                raise BridgeError("admission_limit", 429)
            status = self._status()
            generation = status["generation"]
            if path not in ("/ios04/session", "/ios07/session") and value["core_generation"] != generation:
                raise BridgeError("stale_core", 409)
            scope = self._scope if path == "/ios04/session" else self._request_scope(value)
            selection = None
            if path == "/ios04/session":
                result = {**self._envelope(generation), "display_name": self._display_name}
            elif path == "/ios07/session":
                self._conversation_capability()
                target, parent = self._conversation_target(scope)
                result = {**self._envelope(generation, scope), "display_name": parent["display_name"]}
                selection = {**{key: target[key] for key in
                                ("number", "state", "version", "metadata_revision", "character_state")},
                             "permission_version": parent["permission_version"]}
            elif path == "/ios07/conversations":
                result = {**self._envelope(generation, scope),
                          "conversations": self._conversations(scope, value["cursor"])}
            elif path in ROLE_ROUTES:
                result = {**self._envelope(generation, scope), **self._roles.dispatch(path, value, scope)}
            elif path in MEMORY_ROUTES:
                result = {**self._envelope(generation, scope), **self._memory.dispatch(path, value, scope)}
            elif path in PERSONA_ROUTES:
                result = {**self._envelope(generation, scope), **self._persona.dispatch(path, value, scope)}
            elif path in SYNC_ROUTES:
                result = {**self._envelope(generation, scope), **self._sync.dispatch(path, value, scope, generation)}
            elif path in MANAGEMENT_ROUTES:
                result = {**self._envelope(generation, scope), **self._management.dispatch(path, value, scope)}
            elif path in RESET_ROUTES:
                result = {**self._envelope(generation, scope), **self._context_reset.dispatch(path, value, scope)}
            elif path == "/ios04/history":
                result = {**self._envelope(generation, scope), "history": self._history(value["cursor"], scope)}
            elif path == "/ios04/history-status":
                result = {**self._envelope(generation, scope), "history_status": self._history_status(scope)}
            elif path == "/ios04/history-search":
                result = {**self._envelope(generation, scope), **self._search(value, scope)}
            elif path == "/ios04/history-locate":
                result = {**self._envelope(generation, scope), "location": self._locate(value, scope)}
            else:
                fields = {"character_id": scope["character_id"],
                          "conversation_id": scope["conversation_id"], "operation": value["operation"]}
                accepted = None
                if path == "/ios04/submit":
                    self._rpc("submit", **fields, text=value["text"])
                    self._admissions.append({"operation": value["operation"],
                                             "text_sha256": _digest(value["text"]),
                                             **(scope if self._multi_conversation else {})})
                elif path == "/ios04/cancel":
                    accepted = self._rpc("cancel", **fields)["accepted"]
                result = {**self._envelope(generation, scope), **self._operation(value["operation"], generation, scope)}
                if accepted is not None:
                    result["accepted"] = accepted
            if self._status()["generation"] != generation:
                raise BridgeError("stale_core", 409)
            if len(_encoded(result)) > RESPONSE_LIMIT:
                raise BridgeError("response_too_large", 502)
            if path in ROLE_ROUTES:
                self._roles.record(path, value, result)
            dropped = path == "/ios04/submit" and self._drop_submit_response and not self._dropped
            if dropped:
                self._dropped = True
            if path in MANAGEMENT_WRITES and self._drop_management_response and not self._management_dropped:
                dropped = True
                self._management_dropped = True
            if path in MANAGEMENT_WRITES:
                self._management.writes[-1]["response_dropped"] = dropped
            if path == RESET_PATH:
                if self._drop_reset_response and not self._reset_dropped:
                    dropped = True
                    self._reset_dropped = True
                self._context_reset.replies[-1]["response_dropped"] = dropped
            if path == RESET_PREVIEW_PATH:
                self._context_reset.previews[-1]["response_available"] = True
            if path in MEMORY_ROUTES:
                if path == MEMORY_REVIEW and self._drop_memory_response and not self._memory_dropped:
                    dropped = True
                    self._memory_dropped = True
                self._memory.record(path, value, scope, result, dropped=dropped)
            if path in PERSONA_ROUTES:
                if path == PERSONA_CONTROL and self._drop_persona_response and not self._persona_dropped:
                    dropped = True
                    self._persona_dropped = True
                self._persona.record(path, value, scope, result, dropped=dropped)
            if path in SYNC_ROUTES:
                if path == SYNC_ACK and self._drop_sync_response and not self._sync_dropped:
                    dropped = True
                    self._sync_dropped = True
                self._sync.record(path, value, scope, result, dropped=dropped)
            if path in HISTORY_ROUTES:
                self._record_history(path, generation, result)
            elif path in SEARCH_ROUTES:
                self._record_search(path, generation, value, result)
            elif path in CONVERSATION_ROUTES or (self._multi_conversation and path == "/ios04/session"):
                self._record_conversation(path, generation, value, result, selection)
            self._record(path, 200, value, admitted=path == "/ios04/submit", dropped=dropped)
            return result, dropped

    def arm_drop_submit_response(self):
        """Harness-only fault: lose the next submit reply after HTTP seeding."""
        with self._lock:
            if self._closed or self._started is None:
                raise BridgeError("bridge_unavailable")
            if self._dropped:
                raise BridgeError("drop_already_used", 409)
            self._drop_submit_response = True

    def _handler_class(self):
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self):
                super().setup()
                self.connection.settimeout(3)

            def log_message(self, *_args):
                pass

            def _send(self, status, body):
                data = _encoded(body)
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
                self.close_connection = True

            def _authenticate(self):
                if (self.headers.get_all("Host", []) != [f"127.0.0.1:{bridge._port}"]
                        or any(key in self.headers for key in ("Origin", "Referer", "Sec-Fetch-Site"))):
                    raise BridgeError("invalid_origin", 403)
                auth = self.headers.get_all("Authorization", [])
                if (len(auth) != 1 or not auth[0].isascii()
                        or not secrets.compare_digest(auth[0], "Bearer " + bridge._token)):
                    raise BridgeError("unauthorized", 401)

            def _dispatch(self):
                value = None
                acquired = bridge._slots.acquire(blocking=False)
                try:
                    if not acquired:
                        raise BridgeError("bridge_busy", 503)
                    self._authenticate()
                    if self.command == "GET":
                        if self.path != "/ios04/session":
                            raise BridgeError("not_found", 404)
                        if self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length", "0") != "0":
                            raise BridgeError("invalid_request", 400)
                    elif self.command == "POST":
                        if self.path not in POST_ROUTES:
                            raise BridgeError("not_found", 404)
                        if self.headers.get("Transfer-Encoding"):
                            raise BridgeError("invalid_request", 400)
                        length = self.headers.get_all("Content-Length", [])
                        if len(length) != 1 or not re.fullmatch(r"[0-9]{1,8}", length[0]):
                            raise BridgeError("invalid_request", 400)
                        size = int(length[0])
                        if size > REQUEST_LIMIT:
                            raise BridgeError("request_too_large", 413)
                        mime = self.headers.get_all("Content-Type", [])
                        if len(mime) != 1 or mime[0].lower() not in ("application/json", "application/json; charset=utf-8"):
                            raise BridgeError("unsupported_content_type", 415)
                        raw = self.rfile.read(size)
                        if len(raw) != size:
                            raise BridgeError("invalid_request", 400)
                        try:
                            value = json.loads(raw.decode("utf-8"), object_pairs_hook=_strict_object,
                                               parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()))
                        except (ValueError, UnicodeError, RecursionError):
                            raise BridgeError("invalid_request", 400) from None
                    else:
                        raise BridgeError("method_not_allowed", 405)
                    result, drop = bridge._handle(self.path, value)
                    if drop:
                        self.close_connection = True
                        with suppress(OSError):
                            self.connection.shutdown(socket.SHUT_RDWR)
                        return
                    self._send(200, result)
                except BridgeError as exc:
                    with bridge._lock:
                        bridge._record(self.path if self.path in POST_ROUTES | {"/ios04/session"} else "unlisted", exc.status, value)
                    with suppress(OSError):
                        self._send(exc.status, {"error": {"code": exc.code}})
                except (OSError, TimeoutError):
                    self.close_connection = True
                finally:
                    if acquired:
                        bridge._slots.release()

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = do_TRACE = do_CONNECT = _dispatch

        return Handler

    def pause_http(self):
        """Harness-only fault: stop this listener while retaining the owned Core."""
        server, thread = self._server, self._thread
        self._server = self._thread = None
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=5)

    def resume_http(self):
        if self._closed or self._proc is None or self._proc.poll() is not None:
            raise BridgeError("bridge_unavailable")
        if self._server is not None:
            raise BridgeError("listener_already_running", 409)
        self._server = _Server(("127.0.0.1", self._port or 0), self._handler_class())
        self._port = self._server.server_port
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()

    def audit(self):
        with self._lock:
            if self._final_audit is not None:
                return json.loads(json.dumps(self._final_audit))
            rows, history, search_contents, conversations = [], [], {}, []
            management_audit = None
            reset_audit = None
            role_audit = None
            memory_audit = None
            persona_audit = None
            purpose_rows = None
            proactive_settings = None
            store_schema = None
            path = self._state / "core.sqlite" if self._state is not None else None
            if path is not None and path.exists():
                db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
                db.row_factory = sqlite3.Row
                try:
                    db.execute("BEGIN")  # One consistent ledger/history read while Core can still settle.
                    store_schema = db.execute("PRAGMA user_version").fetchone()[0]
                    purpose_rows = {name: db.execute("SELECT count(*) FROM " + name).fetchone()[0] for name in PURPOSE_TABLES}
                    proactive_settings = [dict(row) for row in db.execute(
                        "SELECT * FROM proactive_settings ORDER BY owner_id, character_id")]
                    for row in db.execute("""
                        SELECT o.id,o.input,q.id AS turn_id,q.owner_id,q.character_id,q.conversation_id,
                               coalesce(t.state,'queued') AS turn_state,m.text AS response
                        FROM operations o LEFT JOIN conversation_turns q ON q.operation=o.id
                        LEFT JOIN turns t ON t.operation=o.id LEFT JOIN messages m ON m.operation=o.id ORDER BY o.rowid
                    """):
                        item = dict(row)
                        item["input_sha256"] = _digest(item.pop("input"))
                        item["response_sha256"] = _digest(item.pop("response"))
                        rows.append(item)
                    for row in db.execute("""
                        SELECT h.seq,h.operation,q.id AS turn_id,h.kind,h.content,h.state,
                               q.owner_id,q.character_id,q.conversation_id,
                               e.source_event_id,e.message_id
                        FROM conversation_history h LEFT JOIN conversation_turns q ON q.operation=h.operation
                        LEFT JOIN experience_sources e ON e.history_seq=h.seq ORDER BY h.seq
                    """):
                        item = dict(row)
                        content = item.pop("content")
                        item["content_sha256"] = _digest(content)
                        if not self._multi_conversation:
                            for key in self._scope:
                                item.pop(key)
                        if self._search_reads or self._location_reads:
                            search_contents[item["seq"]] = content
                        history.append(item)
                    if self._multi_conversation:
                        for row in db.execute("""
                            SELECT d.id AS conversation_id,d.owner_id,d.character_id,d.rowid AS number,
                                   d.state,d.version,d.created_at,d.title,d.metadata_revision,
                                   c.state AS character_state,c.permission_version,p.display_name
                            FROM conversations d JOIN characters c
                              ON (c.owner_id,c.id)=(d.owner_id,d.character_id)
                            JOIN character_profiles p ON (p.owner_id,p.character_id)=(c.owner_id,c.id)
                            ORDER BY d.id
                        """):
                            item = dict(row)
                            item["title_sha256"] = _digest(item.pop("title"))
                            item["display_name_sha256"] = _digest(item.pop("display_name"))
                            conversations.append(item)
                    if self._management is not None:
                        management_audit = self._management.audit(db)
                        management_audit.update(
                            schema_version=db.execute("PRAGMA user_version").fetchone()[0],
                            live_admissions=db.execute("SELECT count(*) FROM live_admissions").fetchone()[0],
                            proactive_attempts=db.execute("SELECT count(*) FROM proactive_attempts").fetchone()[0],
                            proactive_grants=db.execute("SELECT count(*) FROM proactive_grants").fetchone()[0],
                            proactive_idle_uses=db.execute("SELECT count(*) FROM proactive_idle_use").fetchone()[0])
                    if self._context_reset is not None:
                        reset_audit = self._context_reset.audit(db)
                    if self._roles is not None:
                        role_audit = self._roles.audit(db)
                    if self._memory is not None:
                        memory_audit = self._memory.audit(db)
                    if self._persona is not None:
                        persona_audit = self._persona.audit(db)
                finally:
                    db.close()
            admitted = self._admissions
            by_id = {r["id"]: r for r in rows}
            def same_scope(left, right):
                return all(left.get(k) == right.get(k) for k in self._scope)

            def owned_scope(row):
                if self._roles is not None:
                    return self._roles.permits(row)
                fixed = ("owner_id", "character_id") if self._multi_conversation else self._scope
                return (all(row.get(k) == self._scope[k] for k in fixed)
                        and isinstance(row.get("conversation_id"), str)
                        and IDENTIFIER.fullmatch(row["conversation_id"]) is not None)

            owned = all(owned_scope(row) for row in rows)
            matching = all(r.get("operation") in by_id
                           and r.get("text_sha256") == by_id[r["operation"]]["input_sha256"]
                           and (not self._multi_conversation or same_scope(r, by_id[r["operation"]])) for r in admitted)
            successful = [r for r in self._requests if r["route"] in OPERATION_ROUTES and r["status"] == 200]
            posts_match = all(r.get("operation") in by_id
                              and (not self._multi_conversation or same_scope(r, by_id[r["operation"]])) for r in successful)
            history_by_seq = {r["seq"]: r for r in history}
            def high_for(scope):
                return max((r["seq"] for r in history if same_scope(by_id.get(r["operation"], {}), scope)), default=0)

            def read_owned(read):
                return (read["bridge_id"] == self.bridge_id
                        and read["core_generation"] in self._generations and owned_scope(read))

            read_matches = True
            for read in self._history_reads:
                high = high_for(read)
                read_matches &= read_owned(read)
                if read["route"] == "/ios04/history-status":
                    read_matches &= 0 <= read["history_seq"] <= high
                    continue
                read_matches &= 0 <= read["as_of"] <= high
                for item in read["items"]:
                    durable = history_by_seq.get(item["seq"])
                    read_matches &= (durable is not None and item["seq"] <= read["as_of"]
                                     and same_scope(by_id.get(item["operation"], {}), read)
                                     and all(item[k] == durable[k] for k in
                                             ("operation", "turn_id", "source_event_id", "message_id", "kind", "state"))
                                     and (item["content_sha256"] is None if item["content_omitted"]
                                          else item["content_sha256"] == durable["content_sha256"]))
            def target_matches(target, query_hash):
                durable = history_by_seq.get(target["seq"])
                query = self._search_queries.get(query_hash)
                content = search_contents.get(target["seq"])
                return (durable is not None and isinstance(query, str) and isinstance(content, str)
                        and target["query_sha256"] == query_hash == _digest(query)
                        and query.encode("utf-8") in content.encode("utf-8")
                        and target["protocol"] == "locate-v1" and target["seq"] <= target["as_of"] <= high_for(target)
                        and owned_scope(target) and same_scope(target, by_id.get(target["operation"], {}))
                        and durable["kind"] in ("user", "assistant")
                        and all(target[key] == durable[key] for key in ("message_id", "operation", "turn_id")))

            search_matches = len(self._search_reads) == len(self._search_summaries)
            for read, summaries in zip(self._search_reads, self._search_summaries):
                high = high_for(read)
                search_matches &= read_owned(read) and 0 <= read["as_of"] <= high and len(summaries) == len(read["items"])
                for item, summary in zip(read["items"], summaries):
                    durable = history_by_seq.get(item["seq"])
                    content = search_contents.get(item["seq"])
                    # The visible summary is a literal contiguous fragment,
                    # optionally surrounded by Core's clipping ellipses. Join
                    # it to actual SQLite text without publishing that text.
                    fragment = summary.removeprefix("…").removesuffix("…")
                    search_matches &= (durable is not None and isinstance(content, str)
                                       and item["seq"] <= read["as_of"]
                                       and item["conversation_id"] == read["conversation_id"]
                                       and same_scope(by_id.get(item["operation"], {}), read)
                                       and read["speaker"] in ("all", item["kind"])
                                       and all(item[key] == durable[key] for key in ("message_id", "operation", "turn_id", "kind"))
                                       and item["summary_sha256"] == _digest(summary)
                                       and fragment.encode("utf-8") in content.encode("utf-8")
                                       and item["target"]["as_of"] == read["as_of"]
                                       and all(item["target"][key] == item[key] for key in
                                               ("seq", "message_id", "operation", "turn_id", "conversation_id", "lifecycle"))
                                       and target_matches(item["target"], read["query_sha256"]))
            location_matches = True
            for read in self._location_reads:
                page, target = read["page"], read["target"]
                location_matches &= (read_owned(read) and target_matches(target, read["query_sha256"])
                                     and same_scope(page, read) and same_scope(target, read)
                                     and target["seq"] <= page["as_of"] <= target["as_of"]
                                     and all(page[key] == target[key] for key in ("permission", "lifecycle")))
                for item in page["items"]:
                    durable = history_by_seq.get(item["seq"])
                    location_matches &= (durable is not None and item["seq"] <= page["as_of"]
                                         and same_scope(by_id.get(item["operation"], {}), read)
                                         and all(item[key] == durable[key] for key in
                                                 ("operation", "turn_id", "source_event_id", "message_id", "kind", "state"))
                                         and (item["content_sha256"] is None if item["content_omitted"]
                                              else item["content_sha256"] == durable["content_sha256"]))
            message_counts = {}
            history_owned = all(entry["operation"] in by_id
                                and (not self._multi_conversation or same_scope(entry, by_id[entry["operation"]]))
                                for entry in history)
            history_matches = history_owned
            for operation, row in by_id.items():
                entries = [h for h in history if h["operation"] == operation]
                users = [h for h in entries if h["kind"] == "user"]
                assistants = [h for h in entries if h["kind"] == "assistant"]
                message_counts[operation] = {"user": len(users), "assistant": len(assistants)}
                history_matches &= len(users) == 1 and users[0]["content_sha256"] == row["input_sha256"]
                history_matches &= ((len(assistants) == 1 and assistants[0]["content_sha256"] == row["response_sha256"])
                                    if row["response_sha256"] is not None else not assistants)
            report = {"protocol": PROTOCOL, "bridge_id": self.bridge_id, "adapter": "mock",
                    "purpose_rows": purpose_rows, "proactive_settings": proactive_settings, "store_schema": store_schema,
                    "host_started": self._proc is not None, "core_ready": bool(self._core_pids),
                    "scope": dict(self._scope), "host_pid": self._proc.pid if self._proc else None,
                    "core_pids": sorted(self._core_pids), "core_generations": sorted(self._generations),
                    "operation_count": len(rows), "operation_ids_unique": len(by_id) == len(rows),
                    "all_operations_in_scope": owned, "admitted_requests_match_ledger": matching,
                    "successful_posts_match_ledger": posts_match,
                    "history_reads": list(self._history_reads), "history_reads_match_ledger": bool(read_matches),
                    "history_reads_truncated": sum(self._request_counts[f"{route}:200"] for route in HISTORY_ROUTES) > len(self._history_reads),
                    "search_reads": list(self._search_reads), "search_reads_match_ledger": bool(search_matches),
                    "search_reads_truncated": self._request_counts["/ios04/history-search:200"] > len(self._search_reads),
                    "location_reads": list(self._location_reads), "location_reads_match_ledger": bool(location_matches),
                    "location_reads_truncated": self._request_counts["/ios04/history-locate:200"] > len(self._location_reads),
                    "history_operations_in_ledger": history_owned,
                    "history_matches_operations": history_matches, "messages_per_operation": message_counts,
                    "admissions": list(admitted),
                    "submissions_per_operation": dict(Counter(r["operation"] for r in admitted)),
                    "request_counts": dict(sorted(self._request_counts.items())),
                    "requests": list(self._requests), "requests_truncated": sum(self._request_counts.values()) > len(self._requests),
                    "operations": rows, "history": history, "drop_submit_response": self._drop_submit_response,
                    "submit_response_dropped": self._dropped, "cleanup": None}
            if self._multi_conversation:
                directory = {r["conversation_id"]: r for r in conversations}
                catalog_matches = True
                for read in self._conversation_reads:
                    anchor = directory.get(read["conversation_id"])
                    previous, following = read["request_cursor"], read["next_cursor"]
                    permission = read["parent"]["permission_version"]
                    catalog_matches &= (read_owned(read) and anchor is not None and same_scope(read, anchor)
                                        and self._integer(permission, 1)
                                        and self._valid_conversation_cursor(previous, permission, scope=read)
                                        and self._valid_conversation_cursor(following, permission, scope=read)
                                        and (following is None or (len(read["items"]) == 16
                                             and following["after"] == read["items"][-1]["conversation_id"]))
                                        and all(read["parent"][k] == anchor[k if k != "state" else "character_state"]
                                                for k in ("state", "permission_version", "display_name_sha256")))
                    after = previous["after"] if previous is not None else ""
                    for item in read["items"]:
                        row = directory.get(item["conversation_id"])
                        catalog_matches &= (row is not None and (owned_scope(row) if self._roles is None else
                                            all(row[k] == read[k] for k in ("owner_id", "character_id")))
                                            and item["conversation_id"] > after
                                            and all(item[k] == row[k] for k in item))
                        after = item["conversation_id"]
                selection_matches = True
                for read in self._selection_reads:
                    row = directory.get(read["conversation_id"])
                    fields = ("display_name_sha256",) if read["route"] == "/ios04/session" else (
                        "number", "state", "version", "metadata_revision", "character_state",
                        "permission_version", "display_name_sha256")
                    selection_matches &= (read_owned(read) and row is not None and same_scope(read, row)
                                          and all(read[k] == row[k] for k in fields))
                report.update(multi_conversation=True, conversations=conversations,
                              conversation_reads=list(self._conversation_reads),
                              conversation_reads_match_ledger=bool(catalog_matches),
                              conversation_reads_truncated=self._request_counts["/ios07/conversations:200"] > len(self._conversation_reads),
                              selection_reads=list(self._selection_reads),
                              selection_reads_match_ledger=bool(selection_matches),
                              selection_reads_truncated=sum(self._request_counts[f"{route}:200"]
                                                            for route in ("/ios04/session", "/ios07/session")) > len(self._selection_reads))
            if self._management is not None:
                report.update(management_audit or {"management_writes_match_ledger": False})
                report.update(management_response_dropped=self._management_dropped,
                              management_writes_truncated=sum(self._request_counts[f"{route}:200"] for route in MANAGEMENT_WRITES)
                              != len(self._management.writes))
            if self._context_reset is not None:
                report.update(reset_audit or {"context_reset_matches_ledger": False})
                report.update(context_reset_response_dropped=self._reset_dropped,
                              context_reset_previews_truncated=self._request_counts[f"{RESET_PREVIEW_PATH}:200"]
                              != sum(r.get("response_available") is True for r in self._context_reset.previews),
                              context_reset_replies_truncated=self._request_counts[f"{RESET_PATH}:200"]
                              != sum(type(r.get("response_dropped")) is bool for r in self._context_reset.replies))
            if self._roles is not None:
                report.update(role_audit or {"role_grants_match_ledger": False})
                report.update(role_selection=True,
                              role_observations_truncated=sum(self._request_counts[f"{route}:200"] for route in ROLE_ROUTES)
                              != len(self._roles.observations))
            if self._memory is not None:
                report.update(memory_audit or {"memory_receipts_match_ledger": False})
                report.update(memory_center=True, memory_response_dropped=self._memory_dropped,
                              memory_reads_truncated=sum(self._request_counts[f"{route}:200"] for route in MEMORY_ROUTES - {MEMORY_REVIEW})
                              != len(self._memory.reads),
                              memory_replies_truncated=self._request_counts[f"{MEMORY_REVIEW}:200"]
                              != sum(type(row.get("response_dropped")) is bool for row in self._memory.replies))
            if self._persona is not None:
                report.update(persona_audit or {"persona_receipts_match_ledger": False})
                report.update(persona_center=True, persona_response_dropped=self._persona_dropped,
                              persona_reads_truncated=sum(self._request_counts[f"{route}:200"] for route in PERSONA_ROUTES - {PERSONA_CONTROL})
                              != len(self._persona.reads),
                              persona_replies_truncated=self._request_counts[f"{PERSONA_CONTROL}:200"]
                              != sum(type(row.get("response_dropped")) is bool for row in self._persona.replies))
            if self._sync is not None:
                report.update(incremental_sync=True, sync_response_dropped=self._sync_dropped,
                              **self._sync.audit_summary())
            return report

    def copy_sqlite(self, destination):
        source = (self._state / "core.sqlite").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(source, uri=True)) as db:
            with closing(sqlite3.connect(destination)) as copy:
                destination.chmod(0o600)
                db.backup(copy)

    def close(self):
        if self._closed:
            return
        self.pause_http()
        with self._lock:
            self._closed = True
            if self._proc is not None and self._proc.poll() is None:
                with suppress(BridgeError):
                    self._rpc("stop")
                if self._proc.stdin is not None:
                    self._proc.stdin.close()
                try:
                    self._proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self._proc.terminate()
                    try:
                        self._proc.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        self._proc.kill()
                        self._proc.wait(timeout=3)
            host_stopped = self._proc is None or self._proc.poll() is not None
            cores_stopped = True
            for pid in self._core_pids:
                try:
                    os.kill(pid, 0)
                    cores_stopped = False
                except ProcessLookupError:
                    pass
            if self._stderr is not None:
                self._stderr.close()
            audit_failed = False
            try:
                report = self.audit()
                if report["store_schema"] is not None:
                    # Core and HTTP are stopped. Retain the actual database for
                    # the acceptance oracle before deleting the private profile.
                    snapshot = self.output_directory / "purpose-final.sqlite"
                    self.copy_sqlite(snapshot)
                    with snapshot.open("rb") as stream:
                        report["purpose_sqlite_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
            except Exception:
                # A partially initialized/corrupt SQLite profile must not
                # prevent removal of this bridge's owned temporary state.
                # Keep a failed receipt, without exposing database paths or
                # mistaking an unread ledger for an empty successful ledger.
                audit_failed = True
                report = {"protocol": PROTOCOL, "bridge_id": self.bridge_id,
                          "audit_error": "audit_failed", "operation_count": None,
                          "operation_ids_unique": False, "all_operations_in_scope": False,
                          "admitted_requests_match_ledger": False, "successful_posts_match_ledger": False,
                          "history_reads_match_ledger": False, "history_reads_truncated": True,
                          "search_reads_match_ledger": False, "search_reads_truncated": True,
                          "location_reads_match_ledger": False, "location_reads_truncated": True,
                          "history_operations_in_ledger": False, "history_matches_operations": False}
                if self._multi_conversation:
                    report.update(multi_conversation=True, conversation_reads_match_ledger=False,
                                  conversation_reads_truncated=True, selection_reads_match_ledger=False,
                                  selection_reads_truncated=True)
                if self._memory is not None:
                    report.update(memory_center=True, memory_receipts_match_ledger=False,
                                  memory_reads_truncated=True, memory_replies_truncated=True)
                if self._persona is not None:
                    report.update(persona_center=True, persona_receipts_match_ledger=False,
                                  persona_reads_truncated=True, persona_replies_truncated=True)
                if self._sync is not None:
                    report.update(incremental_sync=True, sync_read_count=0,
                                  sync_ack_count=0, sync_persisted_pairings=0)
            finally:
                if self._temporary is not None:
                    self._temporary.cleanup()
            port_closed = True
            if self._port is not None:
                with socket.socket() as probe:
                    probe.settimeout(0.2)
                    port_closed = probe.connect_ex(("127.0.0.1", self._port)) != 0
            report["cleanup"] = {"http_closed": port_closed, "host_stopped": host_stopped,
                                 "core_processes_stopped": cores_stopped,
                                 "private_state_removed": self._state is None or not self._state.exists()}
            self._final_audit = report
            self.output_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = self.output_directory / "audit.json"
            path.write_bytes(_encoded(report) + b"\n")
            path.chmod(0o600)
            if audit_failed:
                raise BridgeError("audit_failed") from None
