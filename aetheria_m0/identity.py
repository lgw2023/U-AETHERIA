"""Local Owner, Character, Profile and Actor authority."""
from hashlib import sha256
import json
import re
import time
from typing import NamedTuple
from uuid import uuid4


class Rejected(Exception):
    pass


class Scope(NamedTuple):
    owner_id: str | None
    character_id: str | None
    conversation_id: str | None


LEGACY = Scope(None, None, None)
ID = re.compile(r"[a-zA-Z0-9_-]{1,64}\Z")
PROFILE_FIELDS = ("display_name", "description", "language", "model_ref", "outfit_ref")


def valid_id(value):
    return isinstance(value, str) and bool(ID.fullmatch(value))


def now_ms():
    return time.time_ns() // 1_000_000


def new_id():
    return uuid4().hex


def version_check(expected, current):
    if type(expected) is not int or expected < 1:
        raise Rejected("invalid_request")
    if expected != current:
        raise Rejected("version_conflict")


def profile_fields(fields, *, create=False):
    if not isinstance(fields, dict) or not fields or fields.keys() - set(PROFILE_FIELDS):
        raise Rejected("invalid_request")
    result = {"description": "", "language": "zh", "model_ref": None, "outfit_ref": None} if create else {}
    for key, value in fields.items():
        if key in {"model_ref", "outfit_ref"} and value is None:
            result[key] = None
            continue
        limit = {"display_name": 80, "description": 1200, "language": 24,
                 "model_ref": 128, "outfit_ref": 128}[key]
        if not isinstance(value, str) or len(json.dumps(value, ensure_ascii=True)) > limit + 2:
            raise Rejected("invalid_request")
        if key != "description" and not value.strip():
            raise Rejected("invalid_request")
        result[key] = value.strip()
    if create and "display_name" not in result:
        raise Rejected("invalid_request")
    return result


class Identity:
    def __init__(self, db):
        self.db = db
        self.owner_id = db.execute("SELECT id FROM owners WHERE local_slot=1").fetchone()[0]

    def owner(self):
        row = self.db.execute("""
            SELECT o.id AS owner_id,o.created_at,a.id AS actor_id FROM owners o
            JOIN actors a ON a.owner_id=o.id AND a.kind='owner' WHERE o.id=?
        """, (self.owner_id,)).fetchone()
        return dict(row)

    def confirm_external(self, character, label):
        profile = self.get(character)
        if profile["state"] != "active":
            raise Rejected("archived")
        if not isinstance(label, str) or not label.strip() or len(label) > 40:
            raise Rejected("invalid_request")
        subject = new_id()
        with self.db:
            self.db.execute("INSERT INTO memory_subjects VALUES (?,?,?,'external',NULL,?,?)",
                            (self.owner_id, character, subject, label.strip(), now_ms()))
        return {"character_id": character, "subject_actor_id": subject, "kind": "external"}

    def get(self, character_id):
        row = self.db.execute("""
            SELECT c.id AS character_id,c.owner_id,c.state,c.permission_version,c.created_at,
                   p.version,p.display_name,p.description,p.language,p.model_ref,p.outfit_ref,p.updated_at,
                   a.id AS actor_id
            FROM characters c JOIN character_profiles p ON p.character_id=c.id
            JOIN actors a ON a.character_id=c.id AND a.kind='character'
            WHERE c.owner_id=? AND c.id=?
        """, (self.owner_id, character_id)).fetchone()
        if row is None:
            raise Rejected("not_found")
        return dict(row)

    def list(self, after, state=None, *, start_at=None):
        ids = [row[0] for row in self.db.execute("""
            SELECT id FROM characters WHERE owner_id=? AND id>? AND id>=? AND (? IS NULL OR state=?) ORDER BY id LIMIT 17
        """, (self.owner_id, after or "", start_at or "", state, state))]
        return {"items": [self.get(character) for character in ids[:16]],
                "next_cursor": ids[15] if len(ids) > 16 else None}

    def create(self, fields):
        with self.db:
            return self._create(fields)

    def _create(self, fields):
        profile = profile_fields(fields, create=True)
        character = new_id()
        timestamp = now_ms()
        self.db.execute("INSERT INTO characters(id,owner_id,state,created_at) VALUES (?,?,'active',?)",
                        (character, self.owner_id, timestamp))
        self.db.execute("INSERT INTO character_profiles VALUES (?,?,1,?,?,?,?,?,?)",
                        (character, self.owner_id, *(profile[key] for key in PROFILE_FIELDS), timestamp))
        self.db.executemany("INSERT INTO actors VALUES (?,?,?,?)",
                            [(new_id(), self.owner_id, character, kind) for kind in ("character", "agent")])
        return self.get(character)

    def copy(self, character, name):
        source = self.get(character)
        fields = {key: source[key] for key in ("display_name", "description", "language")}
        if name is not None:
            fields["display_name"] = name
        return self.create(fields)

    def edit(self, character, fields, expected):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return self._edit(character, fields, expected)

    def _edit(self, character, fields, expected):
        current = self.get(character)
        if current["state"] != "active":
            raise Rejected("archived")
        version_check(expected, current["version"])
        patch = profile_fields(fields)
        profile = {**current, **patch}
        self.db.execute("""
            UPDATE character_profiles SET version=version+1,display_name=?,description=?,language=?,
                   model_ref=?,outfit_ref=?,updated_at=? WHERE character_id=?
        """, (*(profile[key] for key in PROFILE_FIELDS), now_ms(), character))
        return self.get(character)

    def write_profile(self, method, request, withdraw=None):
        key = request.get("request_key")
        if not isinstance(key, str) or not key.strip() or len(key) > 128:
            raise Rejected("invalid_request")
        if request.get("owner_id", self.owner_id) != self.owner_id:
            raise Rejected("stale_owner")
        fields = request.get("profile")
        creating = method == "character_create"
        character = request.get("character_id")
        expected = request.get("expected_version")
        payload = {"method": method, "profile": fields}
        lifecycle = method in ("character_copy", "character_archive", "character_restore")
        if lifecycle:
            payload = {"method": method}
            if method == "character_copy":
                payload["display_name"] = request.get("display_name")
        if not creating:
            payload.update(character_id=character, expected_version=expected)
        def digest_of(parameters):
            return sha256(json.dumps(parameters, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

        digest = digest_of({**payload, "owner_id": self.owner_id})
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            receipt = self.db.execute("""
                SELECT digest,result FROM identity_receipts WHERE owner_id=? AND request_key=?
            """, (self.owner_id, key)).fetchone()
            if receipt:
                # A10 stored the Owner in the receipt primary key only.
                if receipt["digest"] != digest and (lifecycle or receipt["digest"] != digest_of(payload)):
                    raise Rejected("id_conflict")
                return json.loads(receipt["result"])
            if method == "character_copy":
                source = self.get(character)
                version_check(expected, source["version"])
                if source["state"] != "active":
                    raise Rejected("archived")
                result = self._create(dict(display_name=payload["display_name"], description=source["description"],
                                           language=source["language"]))
            elif lifecycle:
                state = "archived" if method == "character_archive" else "active"
                result = self._set_state(character, state, expected, withdraw)
            elif creating:
                result = self._create(fields)
            else:
                result = self._edit(character, fields, expected)
            self.db.execute("""
                INSERT INTO identity_receipts(owner_id, request_key, method, digest, character_id, result)
                VALUES (?,?,?,?,?,?)
            """, (self.owner_id, key, method, digest, result["character_id"], json.dumps(result)))
            return result

    def set_state(self, character, state, expected, withdraw):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return self._set_state(character, state, expected, withdraw)

    def _set_state(self, character, state, expected, withdraw):
        current = self.get(character)
        version_check(expected, current["version"])
        if current["state"] == state:
            return current
        self.db.execute("UPDATE characters SET state=?,permission_version=permission_version+1 WHERE id=?",
                        (state, character))
        self.db.execute("UPDATE character_profiles SET version=version+1,updated_at=? WHERE character_id=?",
                        (now_ms(), character))
        if state == "archived":
            withdraw(self.owner_id, character)
        return self.get(character)
