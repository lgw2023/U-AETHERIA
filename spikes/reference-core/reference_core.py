"""Experimental reference model for U-AETHERIA domain invariants.

This is a small executable specification, not production application code.
"""
from __future__ import annotations

import sqlite3
from typing import Any


class DomainError(Exception):
    pass


class Conflict(DomainError):
    pass


class NotAuthorized(DomainError):
    pass


class ReferenceCore:
    def __init__(self, db: sqlite3.Connection | None = None):
        self.db = db or sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self._create_schema()

    def _create_schema(self) -> None:
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS owners(
              owner_id TEXT PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS characters(
              owner_id TEXT NOT NULL,
              character_id TEXT NOT NULL,
              PRIMARY KEY(owner_id, character_id),
              FOREIGN KEY(owner_id) REFERENCES owners(owner_id)
            );
            CREATE TABLE IF NOT EXISTS actors(
              owner_id TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              PRIMARY KEY(owner_id, actor_id),
              FOREIGN KEY(owner_id) REFERENCES owners(owner_id)
            );
            CREATE TABLE IF NOT EXISTS memory_items(
              owner_id TEXT NOT NULL,
              character_id TEXT NOT NULL,
              memory_id TEXT NOT NULL,
              subject_actor_id TEXT NOT NULL,
              version INTEGER NOT NULL,
              content TEXT NOT NULL,
              status TEXT NOT NULL,
              PRIMARY KEY(owner_id, character_id, memory_id),
              FOREIGN KEY(owner_id, character_id)
                REFERENCES characters(owner_id, character_id),
              FOREIGN KEY(owner_id, subject_actor_id)
                REFERENCES actors(owner_id, actor_id)
            );
            CREATE TABLE IF NOT EXISTS memory_tombstones(
              owner_id TEXT NOT NULL,
              character_id TEXT NOT NULL,
              memory_id TEXT NOT NULL,
              reason TEXT NOT NULL,
              PRIMARY KEY(owner_id, character_id, memory_id),
              FOREIGN KEY(owner_id, character_id, memory_id)
                REFERENCES memory_items(owner_id, character_id, memory_id)
            );
            CREATE TABLE IF NOT EXISTS persona_versions(
              owner_id TEXT NOT NULL,
              character_id TEXT NOT NULL,
              version INTEGER NOT NULL,
              values_json TEXT NOT NULL,
              PRIMARY KEY(owner_id, character_id, version),
              FOREIGN KEY(owner_id, character_id)
                REFERENCES characters(owner_id, character_id)
            );
            CREATE TABLE IF NOT EXISTS persona_fields(
              owner_id TEXT NOT NULL,
              character_id TEXT NOT NULL,
              field_id TEXT NOT NULL,
              mutability TEXT NOT NULL,
              locked INTEGER NOT NULL DEFAULT 0,
              value TEXT NOT NULL,
              PRIMARY KEY(owner_id, character_id, field_id),
              FOREIGN KEY(owner_id, character_id)
                REFERENCES characters(owner_id, character_id)
            );
            CREATE TABLE IF NOT EXISTS relationship_events(
              owner_id TEXT NOT NULL,
              character_id TEXT NOT NULL,
              subject_actor_id TEXT NOT NULL,
              dimension TEXT NOT NULL,
              source_event_id TEXT NOT NULL,
              delta REAL NOT NULL,
              PRIMARY KEY(owner_id, character_id, subject_actor_id, dimension, source_event_id),
              FOREIGN KEY(owner_id, character_id)
                REFERENCES characters(owner_id, character_id),
              FOREIGN KEY(owner_id, subject_actor_id)
                REFERENCES actors(owner_id, actor_id)
            );
            CREATE TABLE IF NOT EXISTS relationship_state(
              owner_id TEXT NOT NULL,
              character_id TEXT NOT NULL,
              subject_actor_id TEXT NOT NULL,
              dimension TEXT NOT NULL,
              value REAL NOT NULL,
              PRIMARY KEY(owner_id, character_id, subject_actor_id, dimension),
              FOREIGN KEY(owner_id, character_id)
                REFERENCES characters(owner_id, character_id),
              FOREIGN KEY(owner_id, subject_actor_id)
                REFERENCES actors(owner_id, actor_id)
            );
            CREATE TABLE IF NOT EXISTS consent_grants(
              owner_id TEXT NOT NULL,
              character_id TEXT NOT NULL,
              participant_id TEXT NOT NULL,
              scope TEXT NOT NULL,
              status TEXT NOT NULL,
              version INTEGER NOT NULL,
              PRIMARY KEY(owner_id, character_id, participant_id, scope),
              FOREIGN KEY(owner_id, character_id)
                REFERENCES characters(owner_id, character_id)
            );
            CREATE TABLE IF NOT EXISTS permissions(
              owner_id TEXT NOT NULL,
              permission_id TEXT NOT NULL,
              version INTEGER NOT NULL,
              status TEXT NOT NULL,
              PRIMARY KEY(owner_id, permission_id),
              FOREIGN KEY(owner_id) REFERENCES owners(owner_id)
            );
            CREATE TABLE IF NOT EXISTS observations(
              owner_id TEXT NOT NULL,
              observation_id TEXT NOT NULL,
              permission_id TEXT NOT NULL,
              permission_version INTEGER NOT NULL,
              summary TEXT NOT NULL,
              status TEXT NOT NULL,
              PRIMARY KEY(owner_id, observation_id),
              FOREIGN KEY(owner_id, permission_id)
                REFERENCES permissions(owner_id, permission_id)
            );
            CREATE TABLE IF NOT EXISTS goals(
              owner_id TEXT NOT NULL,
              character_id TEXT NOT NULL,
              goal_id TEXT NOT NULL,
              status TEXT NOT NULL,
              action_kind TEXT NOT NULL,
              PRIMARY KEY(owner_id, character_id, goal_id),
              FOREIGN KEY(owner_id, character_id)
                REFERENCES characters(owner_id, character_id)
            );
            """
        )
        self.db.commit()

    def create_owner(self, owner_id: str) -> None:
        self.db.execute("INSERT INTO owners VALUES (?)", (owner_id,))
        self.db.commit()

    def create_character(self, owner_id: str, character_id: str) -> None:
        self.db.execute(
            "INSERT INTO characters(owner_id, character_id) VALUES (?, ?)",
            (owner_id, character_id),
        )
        self.db.commit()

    def create_actor(self, owner_id: str, actor_id: str) -> None:
        self.db.execute(
            "INSERT INTO actors(owner_id, actor_id) VALUES (?, ?)",
            (owner_id, actor_id),
        )
        self.db.commit()

    def add_memory(
        self, owner_id: str, character_id: str, memory_id: str,
        subject_actor_id: str, content: str
    ) -> None:
        self.db.execute(
            """INSERT INTO memory_items
               (owner_id, character_id, memory_id, subject_actor_id,
                version, content, status)
               VALUES (?, ?, ?, ?, 1, ?, 'active')""",
            (owner_id, character_id, memory_id, subject_actor_id, content),
        )
        self.db.commit()

    def correct_memory(
        self, owner_id: str, character_id: str, memory_id: str,
        expected_version: int, corrected_content: str
    ) -> int:
        row = self.db.execute(
            """SELECT version, status FROM memory_items
               WHERE owner_id=? AND character_id=? AND memory_id=?""",
            (owner_id, character_id, memory_id),
        ).fetchone()
        if row is None or row["status"] != "active":
            raise DomainError("memory is not active")
        if row["version"] != expected_version:
            raise Conflict("memory version conflict")
        new_version = expected_version + 1
        self.db.execute(
            """UPDATE memory_items SET version=?, content=?
               WHERE owner_id=? AND character_id=? AND memory_id=?""",
            (new_version, corrected_content, owner_id, character_id, memory_id),
        )
        self.db.commit()
        return new_version

    def forget_memory(
        self, owner_id: str, character_id: str, memory_id: str, reason: str
    ) -> None:
        with self.db:
            self.db.execute(
                """UPDATE memory_items SET status='forgotten'
                   WHERE owner_id=? AND character_id=? AND memory_id=?""",
                (owner_id, character_id, memory_id),
            )
            self.db.execute(
                """INSERT OR IGNORE INTO memory_tombstones
                   VALUES (?, ?, ?, ?)""",
                (owner_id, character_id, memory_id, reason),
            )

    def memory_context(self, owner_id: str, character_id: str) -> list[str]:
        rows = self.db.execute(
            """SELECT content FROM memory_items
               WHERE owner_id=? AND character_id=? AND status='active'
               AND NOT EXISTS (
                 SELECT 1 FROM memory_tombstones t
                 WHERE t.owner_id=memory_items.owner_id
                   AND t.character_id=memory_items.character_id
                   AND t.memory_id=memory_items.memory_id
               )""",
            (owner_id, character_id),
        ).fetchall()
        return [row["content"] for row in rows]

    def init_persona(
        self, owner_id: str, character_id: str, fields: dict[str, tuple[str, str]]
    ) -> None:
        import json
        values = {key: value for key, (_, value) in fields.items()}
        with self.db:
            self.db.execute(
                "INSERT INTO persona_versions VALUES (?, ?, 1, ?)",
                (owner_id, character_id, json.dumps(values, sort_keys=True)),
            )
            for field_id, (mutability, value) in fields.items():
                self.db.execute(
                    """INSERT INTO persona_fields
                       (owner_id, character_id, field_id, mutability, locked, value)
                       VALUES (?, ?, ?, ?, 0, ?)""",
                    (owner_id, character_id, field_id, mutability, value),
                )

    def set_field_lock(
        self, owner_id: str, character_id: str, field_id: str, locked: bool
    ) -> None:
        self.db.execute(
            """UPDATE persona_fields SET locked=?
               WHERE owner_id=? AND character_id=? AND field_id=?""",
            (int(locked), owner_id, character_id, field_id),
        )
        self.db.commit()

    def apply_persona_candidate(
        self, owner_id: str, character_id: str, field_id: str,
        new_value: str, base_version: int, source: str,
        evidence_refs: list[str] | None = None,
    ) -> int:
        import json
        current = self.db.execute(
            """SELECT MAX(version) AS version FROM persona_versions
               WHERE owner_id=? AND character_id=?""",
            (owner_id, character_id),
        ).fetchone()["version"]
        if current != base_version:
            raise Conflict("stale persona candidate")
        field = self.db.execute(
            """SELECT mutability, locked FROM persona_fields
               WHERE owner_id=? AND character_id=? AND field_id=?""",
            (owner_id, character_id, field_id),
        ).fetchone()
        if field is None:
            raise DomainError("unknown persona field")
        if field["locked"]:
            raise NotAuthorized("field is locked")
        if source == "reflection" and not evidence_refs:
            raise NotAuthorized("automatic evolution requires evidence references")
        if source == "reflection" and field["mutability"] != "auto_with_evidence":
            raise NotAuthorized("field is not eligible for automatic evolution")
        if source == "user" and field["mutability"] == "immutable":
            raise NotAuthorized("field is immutable")

        row = self.db.execute(
            """SELECT values_json FROM persona_versions
               WHERE owner_id=? AND character_id=? AND version=?""",
            (owner_id, character_id, current),
        ).fetchone()
        values = json.loads(row["values_json"])
        values[field_id] = new_value
        next_version = current + 1
        with self.db:
            self.db.execute(
                """INSERT INTO persona_versions VALUES (?, ?, ?, ?)""",
                (owner_id, character_id, next_version, json.dumps(values, sort_keys=True)),
            )
            self.db.execute(
                """UPDATE persona_fields SET value=?
                   WHERE owner_id=? AND character_id=? AND field_id=?""",
                (new_value, owner_id, character_id, field_id),
            )
        return next_version

    def apply_relationship_event(
        self, owner_id: str, character_id: str, subject_actor_id: str,
        dimension: str, source_event_id: str, delta: float
    ) -> float:
        with self.db:
            cursor = self.db.execute(
                """INSERT OR IGNORE INTO relationship_events
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (owner_id, character_id, subject_actor_id, dimension, source_event_id, delta),
            )
            row = self.db.execute(
                """SELECT value FROM relationship_state
                   WHERE owner_id=? AND character_id=? AND subject_actor_id=? AND dimension=?""",
                (owner_id, character_id, subject_actor_id, dimension),
            ).fetchone()
            value = row["value"] if row else 0.0
            if cursor.rowcount:
                value = max(0.0, min(100.0, value + delta))
                self.db.execute(
                    """INSERT INTO relationship_state VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(owner_id, character_id, subject_actor_id, dimension)
                       DO UPDATE SET value=excluded.value""",
                    (owner_id, character_id, subject_actor_id, dimension, value),
                )
        return value

    def grant_consent(
        self, owner_id: str, character_id: str, participant_id: str,
        scope: str, version: int
    ) -> None:
        self.db.execute(
            """INSERT INTO consent_grants VALUES (?, ?, ?, ?, 'granted', ?)
               ON CONFLICT(owner_id, character_id, participant_id, scope)
               DO UPDATE SET status='granted', version=excluded.version""",
            (owner_id, character_id, participant_id, scope, version),
        )
        self.db.commit()

    def revoke_consent(
        self, owner_id: str, character_id: str, participant_id: str,
        scope: str, expected_version: int
    ) -> None:
        row = self.db.execute(
            """SELECT version FROM consent_grants
               WHERE owner_id=? AND character_id=? AND participant_id=? AND scope=?""",
            (owner_id, character_id, participant_id, scope),
        ).fetchone()
        if row is None or row["version"] != expected_version:
            raise Conflict("consent version conflict")
        self.db.execute(
            """UPDATE consent_grants SET status='revoked', version=version+1
               WHERE owner_id=? AND character_id=? AND participant_id=? AND scope=?""",
            (owner_id, character_id, participant_id, scope),
        )
        self.db.commit()

    def consent_is_granted(
        self, owner_id: str, character_id: str, participant_id: str, scope: str
    ) -> bool:
        row = self.db.execute(
            """SELECT status FROM consent_grants
               WHERE owner_id=? AND character_id=? AND participant_id=? AND scope=?""",
            (owner_id, character_id, participant_id, scope),
        ).fetchone()
        return bool(row and row["status"] == "granted")

    def set_permission(
        self, owner_id: str, permission_id: str, version: int, status: str
    ) -> None:
        self.db.execute(
            """INSERT INTO permissions VALUES (?, ?, ?, ?)
               ON CONFLICT(owner_id, permission_id)
               DO UPDATE SET version=excluded.version, status=excluded.status""",
            (owner_id, permission_id, version, status),
        )
        self.db.commit()

    def record_observation(
        self, owner_id: str, observation_id: str, permission_id: str,
        permission_version: int, summary: str
    ) -> None:
        row = self.db.execute(
            """SELECT version, status FROM permissions
               WHERE owner_id=? AND permission_id=?""",
            (owner_id, permission_id),
        ).fetchone()
        if row is None or row["status"] != "granted" or row["version"] != permission_version:
            raise NotAuthorized("permission is revoked or stale")
        self.db.execute(
            """INSERT INTO observations VALUES (?, ?, ?, ?, ?, 'accepted')""",
            (owner_id, observation_id, permission_id, permission_version, summary),
        )
        self.db.commit()

    def create_goal(
        self, owner_id: str, character_id: str, goal_id: str, action_kind: str
    ) -> None:
        self.db.execute(
            "INSERT INTO goals VALUES (?, ?, ?, 'proposed', ?)",
            (owner_id, character_id, goal_id, action_kind),
        )
        self.db.commit()

    def accept_goal(self, owner_id: str, character_id: str, goal_id: str) -> None:
        self.db.execute(
            """UPDATE goals SET status='active'
               WHERE owner_id=? AND character_id=? AND goal_id=? AND status='proposed'""",
            (owner_id, character_id, goal_id),
        )
        self.db.commit()

    def goal_status(self, owner_id: str, character_id: str, goal_id: str) -> str:
        row = self.db.execute(
            """SELECT status FROM goals
               WHERE owner_id=? AND character_id=? AND goal_id=?""",
            (owner_id, character_id, goal_id),
        ).fetchone()
        if row is None:
            raise DomainError("unknown goal")
        return row["status"]
