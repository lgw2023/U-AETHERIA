"""IOS-10 private role directory and explicit scope grants for owned fixtures.

A grant records a verified target identity, not a permission or mutable current
selection. Core remains authoritative for lifecycle, CAS and operation scope.
"""
from hashlib import sha256
import re

CHARACTERS = "/ios10/characters"
CONVERSATIONS = "/ios10/conversations"
SESSION = "/ios10/session"
ROLE_FIELDS = {"target_character_id", "expected_permission_version", "expected_profile_version"}
SESSION_FIELDS = ROLE_FIELDS | {"target_conversation_id", "expected_version", "expected_metadata_revision"}
EXTRA_FIELDS = {CHARACTERS: {"cursor"}, CONVERSATIONS: ROLE_FIELDS | {"cursor"}, SESSION: SESSION_FIELDS}
ROUTES = set(EXTRA_FIELDS)
SCOPE_KEYS = ("owner_id", "character_id", "conversation_id")
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
LIMIT = 4096


def identifier(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def integer(value):
    return type(value) is int and 1 <= value < 2 ** 63


def digest(value):
    return None if value is None else sha256(value.encode("utf-8")).hexdigest()


class RoleSelection:
    def __init__(self, bridge, error):
        self.bridge, self.error = bridge, error
        self.grants = set()
        self.observations = []

    @staticmethod
    def key(scope):
        return tuple(scope.get(k) for k in SCOPE_KEYS)

    def permits(self, scope):
        key = self.key(scope)
        return (all(identifier(v) for v in key) and key[0] == self.bridge._scope.get("owner_id")
                and (key == self.key(self.bridge._scope) or key in self.grants))

    def cursor(self, cursor):
        return (cursor is None or (isinstance(cursor, dict) and cursor.keys() == {"owner_id", "after"}
                and cursor["owner_id"] == self.bridge._scope.get("owner_id") and identifier(cursor["after"])))

    def check(self, path, value):
        if path == CHARACTERS:
            if not self.cursor(value["cursor"]):
                raise self.error("invalid_cursor", 409)
            return
        if (not identifier(value["target_character_id"])
                or not all(integer(value[k]) for k in ROLE_FIELDS - {"target_character_id"})):
            raise self.error("invalid_request", 400)
        if path == SESSION and (not identifier(value["target_conversation_id"])
                or not all(integer(value[k]) for k in ("expected_version", "expected_metadata_revision"))):
            raise self.error("invalid_request", 400)

    def project(self, row, owner, character=None):
        if (not isinstance(row, dict) or row.get("owner_id") != owner
                or not identifier(row.get("character_id"))
                or (character is not None and row["character_id"] != character)
                or row.get("state") != "active" or not integer(row.get("permission_version"))
                or not integer(row.get("version")) or not isinstance(row.get("display_name"), str)
                or not row["display_name"].strip()):
            raise self.error("invalid_core_character", 502)
        try:
            if len(row["display_name"].encode("utf-8")) > 1024:
                raise self.error("invalid_core_character", 502)
        except UnicodeEncodeError:
            raise self.error("invalid_core_character", 502) from None
        return {"owner_id": owner, "character_id": row["character_id"], "display_name": row["display_name"],
                "state": "active", "permission_version": row["permission_version"], "profile_version": row["version"]}

    def character(self, row, scope, value):
        item = self.project(row, scope["owner_id"], scope["character_id"])
        if (item["permission_version"] != value["expected_permission_version"]
                or item["profile_version"] != value["expected_profile_version"]):
            raise self.error("version_conflict", 409)
        return item

    def directory(self, owner, cursor):
        page = self.bridge._rpc("character_manage_list", owner_id=owner, filter_state="active",
                                after=None if cursor is None else cursor["after"], start_at=None)
        if (not isinstance(page, dict) or page.keys() != {"items", "next_cursor"}
                or not isinstance(page["items"], list) or len(page["items"]) > 16):
            raise self.error("invalid_core_character", 502)
        items = []
        previous = "" if cursor is None else cursor["after"]
        for row in page["items"]:
            item = self.project(row, owner)
            if item["character_id"] <= previous:
                raise self.error("invalid_core_character", 502)
            previous = item["character_id"]
            items.append(item)
        after = page["next_cursor"]
        if after is not None and (not identifier(after) or len(items) != 16 or after != previous):
            raise self.error("invalid_core_character", 502)
        return {"items": items, "next_cursor": None if after is None else {"owner_id": owner, "after": after}}

    def dispatch(self, path, value, anchor):
        if not self.permits(anchor):
            raise self.error("scope_mismatch", 403)
        if len(self.observations) >= LIMIT:
            raise self.error("role_evidence_limit", 429)
        owner = self.bridge._rpc("owner")
        if not isinstance(owner, dict) or owner.get("owner_id") != anchor["owner_id"]:
            raise self.error("core_identity_mismatch", 502)
        if any(not integer(owner.get(k)) or owner[k] != 1
               for k in ("lifecycle_receipts", "conversation_manager")):
            raise self.error("unsupported_role_selection", 409)
        if path == CHARACTERS:
            return {"characters": self.directory(anchor["owner_id"], value["cursor"])}
        scope = {"owner_id": anchor["owner_id"], "character_id": value["target_character_id"]}
        if path == CONVERSATIONS:
            parent = self.bridge._conversation_parent(scope)
            item = self.character(parent, scope, value)
            page = self.bridge._conversation_page(scope, value["cursor"], parent)
            if self.character(self.bridge._conversation_parent(scope), scope, value) != item:
                raise self.error("version_conflict", 409)
            return {"character": item, "conversations": page}
        scope["conversation_id"] = value["target_conversation_id"]
        if not self.permits(scope) and len(self.grants) >= LIMIT:
            raise self.error("role_evidence_limit", 429)
        target, parent = self.bridge._conversation_target(scope)
        item = self.character(parent, scope, value)
        if (target["version"] != value["expected_version"]
                or target["metadata_revision"] != value["expected_metadata_revision"]):
            raise self.error("version_conflict", 409)
        if not self.bridge._valid_conversation_title(target.get("title")) or "title" not in target:
            raise self.error("invalid_core_conversation", 502)
        conversation = {k: target[k] for k in ("conversation_id", "number", "title", "state", "version", "metadata_revision")}
        return {"selection": {**scope, "character": item, "conversation": conversation}}

    def record(self, path, value, result):
        # Only called by the bridge after final Core generation and size checks.
        def role(row):
            return {**{k: v for k, v in row.items() if k != "display_name"},
                    "display_name_sha256": digest(row["display_name"])}
        def conversation(row):
            return {**{k: v for k, v in row.items() if k != "title"}, "title_sha256": digest(row["title"])}
        record = {"route": path, **{k: result[k] for k in (*SCOPE_KEYS, "bridge_id", "core_generation")},
                  "request": {k: value[k] for k in EXTRA_FIELDS[path]}}
        if path == CHARACTERS:
            page = result["characters"]
            record["characters"] = {"items": [role(row) for row in page["items"]], "next_cursor": page["next_cursor"]}
        elif path == CONVERSATIONS:
            page = result["conversations"]
            record["character"] = role(result["character"])
            record["conversations"] = {"items": [conversation(row) for row in page["items"]],
                                       "next_cursor": page["next_cursor"]}
        else:
            selected = result["selection"]
            record["selection"] = {**{k: selected[k] for k in SCOPE_KEYS},
                                   "character": role(selected["character"]), "conversation": conversation(selected["conversation"])}
            if self.key(selected) != self.key(self.bridge._scope):
                self.grants.add(self.key(selected))
        self.observations.append(record)

    def audit(self, db):
        keys = {self.key(self.bridge._scope), *self.grants}
        valid = all(db.execute("SELECT 1 FROM conversations WHERE (owner_id,character_id,id)=(?,?,?)", key).fetchone()
                    is not None for key in keys)
        return {"role_scope_grants": [dict(zip(SCOPE_KEYS, key)) for key in sorted(keys)],
                "role_grants_match_ledger": valid, "role_observations": list(self.observations),
                "role_schema": db.execute("PRAGMA user_version").fetchone()[0],
                **{"role_" + name: db.execute("SELECT count(*) FROM " + name).fetchone()[0] for name in
                   ("live_admissions", "proactive_attempts", "proactive_grants", "proactive_idle_use", "social_use")}}
