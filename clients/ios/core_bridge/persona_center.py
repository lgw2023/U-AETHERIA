"""IOS-12 owned Persona bridge; Core owns content eligibility and writes."""
import json
import re

from aetheria_m0.identity import Rejected
from aetheria_m0.persona_control_authority import (
    ACTION_FIELDS, STAMP as CORE_STAMP, WRITE, OUTCOME as CORE_OUTCOME,
    digest, fingerprint, positive, revision, receipt_projection, validate_change,
)
from aetheria_m0.persona import value_json

PREFIX = "/ios12/"
STATUS = PREFIX + "status"
CURRENT = PREFIX + "current"
VERSIONS = PREFIX + "versions"
VERSION = PREFIX + "version"
CANDIDATES = PREFIX + "candidates"
INSPECT = PREFIX + "inspect"
CONTROL = PREFIX + "control"
OUTCOME = PREFIX + "control-outcome"
S = {"stamp"}
COMMAND = S | {"request_key", "change"}
EXTRA_FIELDS = {STATUS: set(), CURRENT: S, VERSIONS: S | {"cursor"}, VERSION: S | {"version"},
                CANDIDATES: S | {"cursor"}, INSPECT: S | {"candidate_id"}, CONTROL: COMMAND, OUTCOME: COMMAND}
ROUTES = set(EXTRA_FIELDS)
STAMP_FIELDS = {"permission_version", "anchor_version", "persona_version", "control_revision", "memory_revision"}
VERSION_ACTIONS = {"initial", "edit", "accept", "auto", "rollback"}
CANDIDATE_ACTIONS = {"accept", "reject", "edit_candidate"}
PAGE, LIMIT = 10, 4096


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) is not None


def bounded(value, limit):
    try:
        return isinstance(value, str) and len(value) <= limit and len(value.encode("utf-8")) <= 4 * limit
    except UnicodeEncodeError:
        return False


def valid_stamp(stamp):
    return (isinstance(stamp, dict) and stamp.keys() == STAMP_FIELDS
            and all(positive(stamp[k]) for k in ("permission_version", "anchor_version", "persona_version"))
            and all(revision(stamp[k]) for k in ("control_revision", "memory_revision")))


class PersonaCenter:
    def __init__(self, bridge, error):
        self.bridge, self.error = bridge, error
        self.commands = {}
        self.attempts, self.replies, self.outcomes, self.reads = [], [], [], []

    def invalid(self):
        return self.error("invalid_core_persona", 502)

    def check(self, path, value):
        if path == STATUS:
            return
        if not valid_stamp(value["stamp"]):
            raise self.error("invalid_request", 400)
        if path == VERSION and not positive(value["version"]):
            raise self.error("invalid_request", 400)
        if path == INSPECT and not identifier(value["candidate_id"]):
            raise self.error("invalid_request", 400)
        if path in (CONTROL, OUTCOME):
            if not identifier(value["request_key"]):
                raise self.error("invalid_request", 400)
            try:
                validate_change(value["change"], identifier)
            except Rejected:
                raise self.error("invalid_request", 400) from None
            if value["change"]["expected_persona_version"] != value["stamp"]["persona_version"]:
                raise self.error("invalid_request", 400)

    def capability(self, scope):
        owner = self.bridge._rpc("owner")
        if not isinstance(owner, dict) or owner.get("owner_id") != scope["owner_id"]:
            raise self.error("core_identity_mismatch", 502)
        if any(type(owner.get(k)) is not int or owner[k] != 1 for k in ("persona_review", "persona_control_receipts")):
            raise self.error("unsupported_persona_center", 409)

    def stamp(self, scope):
        stamp = self.bridge._rpc(CORE_STAMP, **scope)
        if not valid_stamp(stamp):
            raise self.invalid()
        return stamp

    def compare(self, actual, expected):
        if actual["permission_version"] != expected["permission_version"]:
            raise self.error("persona_permission_changed", 409)
        if actual != expected:
            raise self.error("version_conflict", 409)

    def binding(self, path, value, scope):
        return digest([path, scope, value["bridge_id"], value["core_generation"], value["stamp"]])

    def cursor(self, path, value, scope):
        cursor = value["cursor"]
        if cursor is None:
            return None
        if (not isinstance(cursor, dict) or cursor.keys() != {"binding", "after"}
                or cursor["binding"] != self.binding(path, value, scope)
                or not (identifier(cursor["after"]) if path == CANDIDATES else positive(cursor["after"]))):
            raise self.error("invalid_cursor", 409)
        return cursor["after"]

    def scoped(self, row, scope):
        return isinstance(row, dict) and all(row.get(k) == scope[k] for k in ("owner_id", "character_id"))

    def value(self, value):
        if value is None:
            return None
        try:
            value_json(value)
        except Rejected:
            raise self.invalid() from None
        return dict(value)

    def version_row(self, row, scope):
        if (not self.scoped(row, scope) or not {"version", "parent_version", "restored_from", "action", "created_at", "candidate_id"} <= row.keys()
                or not positive(row.get("version")) or row.get("action") not in tuple(VERSION_ACTIONS) or not revision(row.get("created_at"))):
            raise self.invalid()
        version, parent, restored = row["version"], row.get("parent_version"), row.get("restored_from")
        if ((version == 1) != (row["action"] == "initial")
                or (parent is not None if version == 1 else not positive(parent) or parent != version - 1)
                or (row["action"] == "rollback") != (restored is not None)
                or (restored is not None and (not positive(restored) or restored >= version))):
            raise self.invalid()
        candidate = row.get("candidate_id")
        if (candidate is not None and not identifier(candidate)) or ((row["action"] in ("accept", "auto")) != (candidate is not None)):
            raise self.invalid()
        return {k: row[k] for k in ("version", "parent_version", "restored_from", "action", "created_at", "candidate_id")}

    def field_schema(self, rows):
        if not isinstance(rows, list) or not 1 <= len(rows) <= 64:
            raise self.invalid()
        out = []
        for row in rows:
            if (not isinstance(row, dict) or not identifier(row.get("id"))
                    or row.get("field_group") not in ("identity", "core", "trait", "dynamic", "relationship")
                    or row.get("mutability") not in ("immutable", "user_only", "auto_with_evidence", "dynamic", "review_only")
                    or row.get("visibility_scope") != "character_private" or not bounded(row.get("value_schema"), 128)
                    or not bounded(row.get("provenance_policy"), 128) or not revision(row.get("evidence_requirements"))
                    or not positive(row.get("version")) or type(row.get("locked")) is not int or row["locked"] not in (0, 1)):
                raise self.invalid()
            item = {k: row[k] for k in ("id", "field_group", "mutability", "value_schema", "provenance_policy", "evidence_requirements", "version")}
            item.update(locked=bool(row["locked"]), writable=row["field_group"] in ("core", "trait")
                        and row["mutability"] not in ("immutable", "dynamic"))
            out.append(item)
        if len({r["id"] for r in out}) != len(out):
            raise self.invalid()
        return out

    def evidence(self, rows, *, reflected=False):
        if not isinstance(rows, list) or len(rows) > 128:
            raise self.invalid()
        result = []
        ids = ("memory_id", "evidence_id", "source_event_id", "conversation_id", "turn_id", "actor_id", "authorized_by")
        for row in rows:
            if (not isinstance(row, dict) or any(not identifier(row.get(k)) for k in ids)
                    or not positive(row.get("memory_version"))
                    or any(not revision(row.get(k)) for k in ("occurred_at", "received_at"))):
                raise self.invalid()
            item = {k: row[k] for k in (*ids, "memory_version", "occurred_at", "received_at")}
            if reflected:
                if (not positive(row.get("preview_number")) or row["preview_number"] > 4
                        or type(row.get("model_cited")) is not int or row["model_cited"] not in (0, 1)
                        or not bounded(row.get("quote"), 4000) or not bounded(row.get("content"), 4000)):
                    raise self.invalid()
                item.update(preview_number=row["preview_number"], model_cited=bool(row["model_cited"]),
                            quote=row["quote"], content=row["content"])
            result.append(item)
        if len({r["evidence_id"] for r in result}) != len(result):
            raise self.invalid()
        return result

    def state(self, row, scope, stamp, version, *, detail=False):
        result = self.version_row(row, scope)
        if (result["version"] != version or row.get("permission_version") != stamp["permission_version"]
                or not positive(row.get("permission_version")) or type(row.get("paused")) is not bool):
            raise self.invalid()
        schema = self.field_schema(row.get("field_schema"))
        fields, origins = row.get("fields"), row.get("field_origins")
        known = {r["id"] for r in schema if r["field_group"] in ("core", "trait")}
        if (not isinstance(fields, dict) or not isinstance(origins, dict) or fields.keys() != origins.keys()
                or not fields.keys() <= known or any(not positive(v) or v > version for v in origins.values())
                or any(v is None for v in fields.values())):
            raise self.invalid()
        result.update(paused=row["paused"], field_schema=schema, fields={k:self.value(v) for k,v in fields.items()}, field_origins=origins)
        if detail:
            changes = row.get("field_changes")
            if not isinstance(changes, list) or len(changes) > len(schema):
                raise self.invalid()
            out = []
            for change in changes:
                if not isinstance(change, dict) or change.keys() != {"field_id", "before", "after"} or not identifier(change["field_id"]) or change["field_id"] not in known:
                    raise self.invalid()
                out.append({"field_id":change["field_id"], "before":self.value(change["before"]), "after":self.value(change["after"])})
            if len({c["field_id"] for c in out}) != len(out):
                raise self.invalid()
            reason = row.get("reason")
            if reason is not None and not bounded(reason, 4000):
                raise self.invalid()
            result.update(field_changes=out, reason=reason, evidence_refs=self.evidence(row.get("evidence_refs")))
        return result

    def candidate(self, row, scope, stamp, target=None):
        if (not self.scoped(row, scope) or not identifier(row.get("id")) or not identifier(row.get("field_id"))
                or (target is not None and row["id"] != target) or not positive(row.get("version"))
                or not positive(row.get("base_persona_version")) or not positive(row.get("permission_version"))
                or row.get("status") not in ("pending", "accepted", "rejected", "stale", "invalid")
                or row.get("evidence_state") not in ("valid", "invalid") or row.get("visibility_scope") != "character_private"
                or not bounded(row.get("extractor"), 128) or type(row.get("edited")) is not bool or type(row.get("locked")) is not bool):
            raise self.invalid()
        result = {k:row[k] for k in ("id", "field_id", "version", "base_persona_version", "status", "evidence_state", "extractor", "edited", "locked")}
        valid = row["evidence_state"] == "valid" and row["permission_version"] == stamp["permission_version"]
        if not valid:
            result["evidence_state"] = "invalid"
            if result["status"] == "pending":
                result["status"] = "invalid"
        if target is not None:
            result.update(before=None, after=None, reason=None, evidence_refs=[])
            if valid:
                if not bounded(row.get("reason"), 4000) or row.get("after") is None:
                    raise self.invalid()
                refs = self.evidence(row.get("evidence_refs"), reflected=row["extractor"] == "persona_reflection")
                if not refs:
                    raise self.invalid()
                result.update(before=self.value(row.get("before")), after=self.value(row["after"]), reason=row["reason"], evidence_refs=refs)
        return result

    def freeze(self, value, scope):
        stamp, key, change = value["stamp"], value["request_key"], value["change"]
        payload = digest(change)
        proof = fingerprint([scope[k] for k in ("owner_id", "character_id", "conversation_id")], key,
                            stamp["permission_version"], stamp["anchor_version"], stamp["control_revision"], stamp["memory_revision"], payload)
        command = {**scope, "request_key":key, "stamp":dict(stamp), "action":change["action"], "payload_sha256":payload, "request_hash":proof}
        if key in self.commands and self.commands[key] != command:
            raise self.error("id_conflict", 409)
        if key not in self.commands and len(self.commands) >= LIMIT:
            raise self.error("persona_evidence_limit", 429)
        self.commands[key] = command
        return command

    def receipt(self, row, value):
        change, stamp = value["change"], value["stamp"]
        action = change["action"]
        expected = stamp["persona_version"] + (action in ("edit", "rollback", "accept"))
        fields = {"action", "version", "control_revision"} | ({"status", "candidate_version"} if action in CANDIDATE_ACTIONS else set())
        if (not isinstance(row, dict) or row.keys() != fields or row["action"] != action
                or not positive(row["version"]) or row["version"] != expected
                or not positive(row["control_revision"]) or row["control_revision"] <= stamp["control_revision"]):
            raise self.invalid()
        if action in CANDIDATE_ACTIONS and (row["status"] != {"accept":"accepted", "reject":"rejected", "edit_candidate":"pending"}[action]
                or not positive(row["candidate_version"]) or row["candidate_version"] != change["expected_candidate_version"] + 1):
            raise self.invalid()
        return dict(row)

    def dispatch(self, path, value, scope):
        if len(self.reads) >= LIMIT or len(self.attempts) >= LIMIT:
            raise self.error("persona_evidence_limit", 429)
        command = self.freeze(value, scope) if path in (CONTROL, OUTCOME) else None
        self.capability(scope)
        rpc = self.bridge._rpc
        if path in (CONTROL, OUTCOME):
            stamp = command["stamp"]
            fields = {**scope, "request_key":command["request_key"], **{"expected_"+k:v for k,v in stamp.items() if k != "persona_version"}}
            if path == OUTCOME:
                result = rpc(CORE_OUTCOME, **fields, payload_sha256=command["payload_sha256"])
                if not isinstance(result, dict) or result.get("outcome") not in ("committed", "not_committed", "unknown"):
                    raise self.invalid()
                committed = result["outcome"] == "committed"
                if result.keys() != ({"outcome", "receipt"} if committed else {"outcome"}):
                    raise self.invalid()
                return {"stamp":stamp, "request_key":command["request_key"], "outcome":result["outcome"],
                        **({"receipt":self.receipt(result["receipt"], value)} if committed else {})}
            self.compare(self.stamp(scope), stamp)
            self.attempts.append(dict(command))
            result = rpc(WRITE, **fields, change=value["change"])
            if not isinstance(result, dict) or result.keys() != {"receipt"}:
                raise self.invalid()
            receipt = self.receipt(result["receipt"], value)
            self.replies.append({**command, "receipt":receipt})
            return {"stamp":stamp, "request_key":command["request_key"], "receipt":receipt}
        stamp = self.stamp(scope)
        if path == STATUS:
            return {"stamp":stamp}
        self.compare(stamp, value["stamp"])
        args = {k:scope[k] for k in ("owner_id", "character_id")}
        if path in (CURRENT, VERSION):
            version = stamp["persona_version"] if path == CURRENT else value["version"]
            row = rpc("persona_get", **args, persona_version=version)
            result = {"persona":self.state(row, scope, stamp, version, detail=path == VERSION)}
        elif path == INSPECT:
            result = {"candidate":self.candidate(rpc("persona_inspect", **args, candidate_id=value["candidate_id"]), scope, stamp, value["candidate_id"])}
        else:
            after = self.cursor(path, value, scope)
            is_candidate = path == CANDIDATES
            page = rpc("persona_candidates", **args, after=after, pending_only=True, limit=PAGE) if is_candidate else rpc("persona_versions", **args, after=after or 0, limit=PAGE)
            if not isinstance(page, dict) or page.keys() != {"items", "next_cursor"} or not isinstance(page["items"], list) or len(page["items"]) > PAGE:
                raise self.invalid()
            items = [self.candidate(r, scope, stamp) if is_candidate else self.version_row(r, scope) for r in page["items"]]
            key = "id" if is_candidate else "version"
            previous = after or ("" if is_candidate else 0)
            ids = [r[key] for r in items]
            if ids != sorted(set(ids)) or (ids and ids[0] <= previous):
                raise self.invalid()
            following = page["next_cursor"]
            if following is not None and (not (identifier(following) if is_candidate else positive(following)) or following <= previous or (ids and following < ids[-1])):
                raise self.invalid()
            # Candidate Core filters unavailable rows after paging: short or empty
            # page with advancing cursor is valid. Never truncate its continuation.
            if not is_candidate and following is not None and (len(items) != PAGE or following != ids[-1]):
                raise self.invalid()
            result = {"items":items, "next_cursor":None if following is None else {"binding":self.binding(path, value, scope), "after":following}}
        self.compare(self.stamp(scope), stamp)
        return {"stamp":stamp, **result}

    def record(self, path, value, scope, result, dropped=False):
        if path == CONTROL:
            self.replies[-1]["response_dropped"] = dropped
        else:
            if path == OUTCOME:
                self.outcomes.append({**self.commands[value["request_key"]], "outcome":result["outcome"],
                                      **({"receipt":result["receipt"]} if "receipt" in result else {})})
            self.reads.append({**scope, "route":path, "bridge_id":value["bridge_id"], "core_generation":value["core_generation"],
                               "request_sha256":digest({k:value[k] for k in EXTRA_FIELDS[path]}), "response_sha256":digest(result)})

    def audit(self, db):
        durable, available, matched = {}, set(), True
        for key, cmd in self.commands.items():
            row = db.execute("SELECT seq,request_hash,action,result FROM persona_reviews WHERE (owner_id,character_id,request_key)=(?,?,?)",
                             (cmd["owner_id"], cmd["character_id"], key)).fetchone()
            if row is not None:
                row = dict(row)
                durable[key] = receipt_projection(row)
                matched &= row["request_hash"] == cmd["request_hash"] and row["action"] == cmd["action"]
            matched &= db.execute("SELECT count(*) FROM persona_reviews WHERE owner_id=? AND request_key=?", (cmd["owner_id"], key)).fetchone()[0] <= 1
        for reply in self.replies:
            key = reply["request_key"]
            good = durable.get(key) == reply["receipt"]
            matched &= good
            if good and reply.get("response_dropped") is False:
                available.add(key)
        for outcome in self.outcomes:
            key = outcome["request_key"]
            if outcome["outcome"] == "committed":
                good = durable.get(key) == outcome["receipt"]
                matched &= good
                if good:
                    available.add(key)
            elif outcome["outcome"] == "not_committed":
                epoch = db.execute("SELECT c.permission_version,d.version FROM characters c JOIN conversations d ON (d.owner_id,d.character_id)=(c.owner_id,c.id) WHERE (c.owner_id,c.id,d.id)=(?,?,?)",
                                   (outcome["owner_id"], outcome["character_id"], outcome["conversation_id"])).fetchone()
                stamp = outcome["stamp"]
                matched &= bool(key not in durable and epoch and epoch[0] >= stamp["permission_version"] and epoch[1] >= stamp["anchor_version"]
                                and (epoch[0] > stamp["permission_version"] or epoch[1] > stamp["anchor_version"]))
        unresolved = sorted(set(durable)-available)
        return {"persona_attempts":self.attempts, "persona_replies":self.replies, "persona_outcomes":self.outcomes, "persona_reads":self.reads,
                "persona_unreconciled_committed_keys":unresolved, "persona_receipts_match_ledger":bool(matched and not unresolved),
                "persona_schema":db.execute("PRAGMA user_version").fetchone()[0]}
