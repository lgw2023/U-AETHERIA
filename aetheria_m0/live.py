"""Local, recipient-bound authorization for the pinned DSH Messages route."""
from dataclasses import dataclass
from contextlib import closing
from hashlib import sha256
import json
import os
import re
import sqlite3
from urllib.parse import urlsplit

from .credential_binding import BINDING, available, database_scope
from .wire import ProtocolError
from .schema_v2 import NATURAL_CHAT

BASE_CATEGORIES = ["current_input", "character_identity", "recent_conversation_text"]
CATEGORIES = BASE_CATEGORIES
MEMORY_CATEGORY = "approved_character_memory"
MEMORY_CATEGORIES = [*BASE_CATEGORIES, MEMORY_CATEGORY]
PERSONA_CATEGORY = "approved_character_persona"
PERSONA_CATEGORIES = [*BASE_CATEGORIES, PERSONA_CATEGORY]
COMBINED_CATEGORIES = [*MEMORY_CATEGORIES, PERSONA_CATEGORY]
STYLE_CATEGORY = "current_emotion_style"
COGNITIVE_CATEGORIES = (MEMORY_CATEGORIES, PERSONA_CATEGORIES, COMBINED_CATEGORIES)
STYLE_ROUTES = tuple([*categories, STYLE_CATEGORY] for categories in COGNITIVE_CATEGORIES)
VALID_CATEGORIES = (BASE_CATEGORIES, *COGNITIVE_CATEGORIES, *STYLE_ROUTES)
FIELDS = {"version", "service", "endpoint", "provider", "model", "credential_ref",
          "data_categories", "max_calls", "max_output_tokens", "enabled", "approved_scope"}


def route_memory_enabled(route):
    return (isinstance(route, dict) and route.get("data_categories") in VALID_CATEGORIES
            and MEMORY_CATEGORY in route["data_categories"])


def route_persona_enabled(route):
    return (isinstance(route, dict) and route.get("data_categories") in VALID_CATEGORIES
            and PERSONA_CATEGORY in route["data_categories"])


def style_grant(public, grant):
    return (public.get("data_categories") in STYLE_ROUTES and public.get("version") == 2
            and public.get("reply_schema") == NATURAL_CHAT
            and sha256(json.dumps(public, sort_keys=True).encode()).hexdigest() == grant)


@dataclass(frozen=True)
class LiveRoute:
    public: dict
    grant: str
    revision: str
    state: str

    @property
    def enabled(self):
        return self.state == "enabled"

    @property
    def memory_enabled(self):
        return route_memory_enabled(self.public)

    @property
    def persona_enabled(self):
        return route_persona_enabled(self.public)

    def remaining(self, db):
        if not self.grant:
            return 0
        used = db.execute("SELECT count(*) FROM live_admissions WHERE grant_id=?", (self.grant,)).fetchone()[0]
        return max(0, self.public["max_calls"] - used)

    def offline_remaining(self, directory):
        database = directory / "core.sqlite"
        if not database.exists():
            return self.public.get("max_calls", 0)
        try:
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
                return self.remaining(db)
        except sqlite3.Error:
            return None

    def categories_status(self, available, remaining):
        available = available and remaining is not None and remaining > 0
        return {"remaining_calls": remaining, "memory_enabled": self.memory_enabled, "persona_enabled": self.persona_enabled,
                "memory_available": available and self.memory_enabled,
                "persona_available": available and self.persona_enabled}

    def snapshot(self):
        return {**self.public, "grant": self.grant}

    def check(self, directory):
        if not self.enabled or read_route(directory) != self:
            raise ProtocolError("route_disabled_or_changed")

    def runtime_root(self, directory):
        return directory / "live-runtime" / self.grant


def read_route(directory):
    path = directory / "live-route.json"
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return LiveRoute({}, "", "", "unconfigured")
    except OSError:
        return LiveRoute({}, "", "", "invalid_configuration")
    scope = None
    if BINDING in os.environ:
        try:
            scope = database_scope(directory)
        except (OSError, sqlite3.Error):
            pass  # Missing or replaced identity cannot use a loaded item.
    route = parse_route(raw, scope)
    # Older unnamed grants selected the reply protocol via a process flag.
    if route.public and route.public.get("reply_schema") != NATURAL_CHAT and route.state != "disabled":
        return LiveRoute(route.public, route.grant, route.revision, "natural_chat_required")
    return route


# A new grant binds the effective token ceiling and generation controls.
# V1 approvals and their 2048-token limit never inherit these defaults.
FLASH_MAX_OUTPUT = 384 * 1024


def parse_route(raw, scope=None):
    revision = sha256(raw).hexdigest()
    try:
        data = json.loads(raw)
        if type(data) is not dict or type(data.get("version")) is not int or data["version"] not in (1, 2):
            raise ValueError
        if str(data.get("reply_schema", "")).startswith("grounded_reply_"):
            return LiveRoute({}, "", revision, "natural_chat_required")
        fields, ceiling = FIELDS, 2048
        if data["version"] == 2:
            fields = FIELDS | {"thinking", "thinking_effort", "public_chars"}
            if "reply_schema" in data:
                if data["reply_schema"] != NATURAL_CHAT:
                    raise ValueError
                fields |= {"reply_schema"}
                if "role_schema" in data:
                    if data["role_schema"] != "semantic_roles_v1":
                        raise ValueError
                    fields |= {"role_schema"}
            ceiling = FLASH_MAX_OUTPUT
            data.setdefault("max_output_tokens", ceiling)
            data.setdefault("thinking", "enabled")
            data.setdefault("thinking_effort", "max")
            data.setdefault("public_chars", 0)
            # Streaming never cuts or rewrites speech to meet a local character cap.
            if data.get("reply_schema") == NATURAL_CHAT and (
                    data.get("role_schema") != "semantic_roles_v1" or data["public_chars"] != 0):
                raise ValueError
            if (data.get("model") != "deepseek-flash" or data["thinking"] not in ("enabled", "disabled")
                    or data["thinking_effort"] not in ("low", "high", "max")
                    or type(data["public_chars"]) is not int or not 0 <= data["public_chars"] <= 8000):
                raise ValueError
        if set(data) != fields:
            raise ValueError
        endpoint = urlsplit(data["endpoint"])
        fixture = endpoint.scheme == "http" and endpoint.hostname == "127.0.0.1" and endpoint.port
        if (not re.fullmatch(r"(?:https://[a-z0-9.-]+|http://127\.0\.0\.1)(?::[0-9]{1,5})?(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*", data["endpoint"])
                or endpoint.port == 0 or not (fixture or endpoint.scheme == "https")
                or data["provider"] != "deepseek-official"
                or not re.fullmatch(r"[\w .-]{1,60}", data["service"])
                or not re.fullmatch(r"[\w.-]{1,100}", data["model"], re.ASCII)
                or not re.fullmatch(r"AETHERIA_[A-Z0-9_]{1,60}_KEY", data["credential_ref"])
                or data["data_categories"] not in VALID_CATEGORIES or type(data["enabled"]) is not bool
                or not isinstance(data["approved_scope"], str)
                or type(data["max_calls"]) is not int or not 1 <= data["max_calls"] <= 64
                or type(data["max_output_tokens"]) is not int or not 1 <= data["max_output_tokens"] <= ceiling):
            raise ValueError
    except (TypeError, AttributeError, KeyError, ValueError, RecursionError):
        return LiveRoute({}, "", revision, "invalid_configuration")
    enabled, approved = data.pop("enabled"), data.pop("approved_scope")
    data["mode"] = "local_fixture" if fixture else "live"
    grant = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    if data["data_categories"] in STYLE_ROUTES and not style_grant(data, grant):
        return LiveRoute({}, "", revision, "invalid_configuration")
    state = "disabled"
    if enabled:
        if data.get("reply_schema") != NATURAL_CHAT and approved == grant:
            state = "natural_chat_required"
        elif approved != grant:
            state = "approval_required"
        elif not available(data, scope):
            state = "credential_missing"
        else:
            state = "enabled"
    return LiveRoute(data, grant, revision, state)
