"""Incremental, per-Store relationship counters and bounded pointers. No retained text."""
from dataclasses import dataclass, field
import json

from . import care, evolution_ledger as ledger
from .continuity import SQL
from .hybrid_recall import epoch


@dataclass
class Window:
    stamp: tuple
    since: int
    until: int
    cursor: int = 0
    dates: set = field(default_factory=set)
    months: set = field(default_factory=set)
    jokes: set = field(default_factory=set)
    collaboration: set = field(default_factory=set)
    sessions: dict = field(default_factory=dict)
    signals: dict = field(default_factory=dict)
    resonance: dict = field(default_factory=dict)

    def add(self, rowid, data):
        day, signal = data["day"], data.get("signals", {})
        self.dates.add(day)
        self.months.add(day[:7])
        if signal.get("cooperate"):
            self.collaboration.add(day)
        if signal.get("humor") == 1:
            self.jokes.add(day)
        # An old event can still be live behind many neutral messages.
        flags = dict(moment=True, code=signal.get("code"), boundary=signal.get("boundary"),
                     quiet=signal.get("humor") == -1,
                     event=signal.get("event") in ("closed", "open", "turn") or data["mood"] == "joy"
                     or abs(signal.get("valence", 0)) >= .35 and signal.get("confidence", 0) >= .6)
        for key, enabled in flags.items():
            if enabled:
                bucket = self.signals.setdefault(key, [])
                bucket.append((data["at"], rowid))
                bucket.sort(reverse=True)
                del bucket[{"boundary": 8, "code": 2}.get(key, 1):]
        session = data["conversation"]
        recent, topics = self.sessions.get(session, ((0, 0), []))
        topics.append((data.get("salience", len(data["summary"])), data["at"], rowid))
        topics.sort(reverse=True)
        self.sessions[session] = max(recent, (data["at"], rowid)), topics[:3]
        if len(self.sessions) > 6:
            del self.sessions[min(self.sessions, key=lambda k: self.sessions[k][0])]

    def candidates(self, conversation, opening):
        ids = {row for group in self.signals.values() for _, row in group}
        sessions = sorted((v for k, v in self.sessions.items() if k != conversation), reverse=True)
        for (_, latest), topics in sessions[:4 if opening else 2]:
            ids.add(latest)
            ids.update(row for _, _, row in topics)
        return ids

    def totals(self, state):
        state.update(days=len(self.dates), months=len(self.months),
                     collaboration=len(self.collaboration), jokes=len(self.jokes))
        if self.jokes and state["humor"] >= 0:
            state["humor"] = 1


def window(store, scope, auth, now, blocked=None):
    if blocked is None:
        from .projection_gate import denied
        blocked = denied(store.db, scope)
    db = store.db
    consent = care.read(db, scope, "dialogue")
    revision = care.read(db, scope, "experience").get("revision", 0)
    stamp = (scope, blocked, tuple(auth[1:]), epoch(db), db.execute("PRAGMA data_version").fetchone()[0], consent, revision)
    cache = getattr(store, "_experience", None)
    head = db.execute("SELECT coalesce(max(rowid),0) FROM evolution_candidates").fetchone()[0]
    if (not cache or cache.stamp != stamp or not cache.since <= now < cache.until or head < cache.cursor):
        # Scheduled validity changes need no write, so epoch alone is insufficient.
        until = db.execute("""SELECT min(t) FROM (
            SELECT valid_until t FROM memory_versions WHERE valid_until>?
            UNION ALL SELECT valid_from FROM memory_versions WHERE valid_from>?
            UNION ALL SELECT expires_at FROM continuous_grants WHERE enabled AND expires_at>?)""",
            (now, now, now)).fetchone()[0]
        cache = Window(stamp, now, until or 2**53-1)
    if cache.cursor != head:
        # Only previously admitted observations. SQLite projects just IDs and
        # inbox hashes from the same access relation, without materializing replies.
        rows = db.execute("""SELECT rowid,reason FROM evolution_candidates NOT INDEXED
            WHERE rowid>? AND (owner_id,character_id,permission_version,extractor,status)=(?,?,?,?,'accepted')""",
            (cache.cursor, *scope, auth[1], ledger.OBSERVATION))
        while page := rows.fetchmany(128):
            chunk = [(i, json.loads(raw)) for i, raw in page]
            sources = [r["source"] for _, d in chunk for r in d["refs"]]
            admitted = dict(db.execute("SELECT source_event_id,source_hash FROM (" + SQL +
                " AND original.binding_hash=g.binding_hash AND x.source_event_id IN (SELECT value FROM json_each(?)))",
                (*scope, *auth[:3], now, now, json.dumps(sources))))
            for rowid, data in chunk:
                # Keep only the newest pointer, even for friction or a veto.
                # Selection revalidates both turns and never searches backwards.
                cue = data.get("resonance")
                if (cue and cue["axis"] in ("wit", "empathy") and
                        data["binding"] == auth[2] and data["profile"] == auth[3]):
                    axis = cue["axis"]
                    cache.resonance[axis] = max(cache.resonance.get(axis, (0, 0)), (data["at"], rowid))
                if (data["binding"] == auth[2] and data["profile"] == auth[3] and data["refs"]
                        and all(r["source"] not in blocked and admitted.get(r["source"]) == r["hash"] for r in data["refs"])):
                    cache.add(rowid, data)
        cache.cursor = head
    store._experience = cache
    return cache


def selected(db, cache, conversation, opening):
    ids = cache.candidates(conversation, opening)
    rows = db.execute("""SELECT reason FROM evolution_candidates WHERE rowid IN (SELECT value FROM json_each(?))
                        AND status='accepted' ORDER BY rowid DESC""", (json.dumps(list(ids)),))
    return sorted((json.loads(raw) for raw, in rows), key=lambda d: d["at"], reverse=True)
