"""Safely scoped keyword retrieval and an opt-in Memory projection."""
from dataclasses import replace
from datetime import datetime, timedelta
import sqlite3

from .memory_relevance import MAX_ELIGIBLE, VM_BUDGET

from .identity import Rejected, now_ms
from .memory import VISIBILITY, digest, time_bound

TYPES = ("fact", "summary", "reflection", "model")
FILTERS = {"subject_actor_id", "memory_type", "visibility_scope", "status", "keyword", "from", "until"}


def filters(query):
    if not isinstance(query, dict) or query.keys() - FILTERS:
        raise Rejected("invalid_request")
    kind, subject, keyword = query.get("memory_type"), query.get("subject_actor_id"), query.get("keyword", "")
    status, visibility = query.get("status", "active"), query.get("visibility_scope", VISIBILITY)
    start, end = query.get("from"), query.get("until")
    if (kind is not None and kind not in TYPES) or (subject is not None and not isinstance(subject, str)):
        raise Rejected("invalid_request")
    if status not in ("active", "historical", "forgotten") or visibility != VISIBILITY:
        raise Rejected("invalid_request")
    if not isinstance(keyword, str) or len(keyword) > 80 or (status == "forgotten" and keyword):
        raise Rejected("invalid_request")
    if start is not None:
        time_bound(start)
    if end is not None:
        time_bound(end)
    if start is not None and end is not None and start >= end:
        raise Rejected("invalid_request")
    return subject, kind, keyword.strip().casefold(), status, visibility, start, end


class KeywordRetrieval:
    """Only the authorized/current CTE is passed to the keyword ranker."""

    def __init__(self, memory):
        self.memory = memory
        self.db = memory.db

    def search(self, character, query, cursor, limit, *, context_only=False, owner_review=False):
        scope, permission = self.memory.access(character)
        subject, kind, keyword, status, visibility, start, end = filters(query)
        if type(limit) is not int or not 1 <= limit <= 12:
            raise Rejected("invalid_request")
        revision = self.db.execute("""
            SELECT coalesce(max(seq),0) FROM memory_reviews WHERE (owner_id,character_id)=(?,?)
        """, scope).fetchone()[0]
        binding = digest([scope, permission, revision, subject, kind, keyword, status, visibility, start, end, context_only])
        if owner_review:
            if context_only or status != "active" or limit > 5:
                raise Rejected("invalid_request")
            binding = digest(["owner-review", binding])
        after = None
        if cursor is not None:
            if (not isinstance(cursor, dict) or cursor.get("binding") != binding
                    or not isinstance(cursor.get("after"), list) or len(cursor["after"]) != 4):
                raise Rejected("invalid_cursor")
            after = cursor["after"]
            if (type(after[0]) is not int or not -(2**63) < after[0] <= 0
                    or type(after[1]) is not int or not -(2**63) < after[1] <= 0
                    or not isinstance(after[2], str) or type(after[3]) is not int
                    or not -(2**63) < after[3] <= -1):
                raise Rejected("invalid_cursor")
        timestamp = now_ms()
        rows = []
        while len(rows) <= limit:
            batch = self.query(scope, permission, subject, kind, keyword, status, visibility, start, end,
                               timestamp, after, limit + 1, context_only, owner_review=owner_review)
            for row in batch:
                if owner_review and row["topic"].startswith("m2."):
                    from .typed_memory import closure
                    try:
                        key = row["id"], row["version"]
                        detail = closure(self.memory, scope, permission, *key)[key]
                    except Rejected:
                        continue
                    row = dict(row, typed=detail)
                rows.append(row)
            if len(batch) <= limit or not owner_review:
                break
            after = [batch[-1][k] for k in ("rank", "time_rank", "id", "version_rank")]
        items = []
        for row in rows[:limit]:
            item = dict(row)
            for key in ("rank", "time_rank", "version_rank"):
                del item[key]
            if item["status"] != "forgotten":
                refs = self.memory.evidence(scope, memory=item["id"], version=item["version"], limit=9)
                item["evidence_refs"] = refs[:8]
                item["more_evidence"] = len(refs) > 8
            if self.memory.assisted_version(item["id"],item["version"]):
                item["assisted"] = True
                if owner_review and self.db.execute("""
                    SELECT 1 FROM memory_reviews a JOIN continuous_results r ON r.candidate_id=a.candidate_id
                    WHERE a.id=? AND a.request_key='daily_' || r.attempt_id
                """, (item["review_id"],)).fetchone():
                    item["automatic"] = True
            if owner_review and self.memory.category_policy:
                metadata = self.db.execute("""SELECT category,stance,automatic FROM memory_version_policy
                    WHERE memory_id=? AND version=?""", (item["id"], item["version"])).fetchone()
                if metadata:
                    item.update(category=metadata[0], stance=metadata[1])
                    if metadata[2]:
                        item["automatic"] = True
            items.append(item)
        next_cursor = None
        if len(rows) > limit:
            row = rows[limit-1]
            next_cursor = {"binding": binding, "after": [row[key] for key in ("rank", "time_rank", "id", "version_rank")]}
        return {"items": items, "next_cursor": next_cursor}

    def query(self, scope, permission, subject, kind, keyword, status, visibility, start, end, timestamp,
              after, limit, context_only, *, exact=None, automatic=False, recipient=None, recall_binding=None,
              metadata_only=False, owner_review=False):
        # The materialized boundary guarantees there is no keyword evaluation on
        # rows outside Owner/Character/Actor/lifecycle/evidence scope.
        if status == "forgotten":
            select = """i.id,i.subject_actor_id,i.memory_type,i.topic,i.visibility_scope,
                        v.version,NULL AS content,'forgotten' AS status,t.created_at AS suppressed_at,
                        v.valid_from,v.valid_until"""
            lifecycle = "t.seq IS NOT NULL AND v.status='active'"
        else:
            select = """i.id,i.subject_actor_id,i.memory_type,i.topic,i.visibility_scope,
                        v.version,v.content,v.status,v.sensitivity,v.permission_version,v.occurred_at,v.received_at,
                        v.valid_from,v.valid_until,v.confidence,v.importance,v.change_reason,v.review_id,v.created_by,v.created_at"""
            lifecycle = """t.seq IS NULL AND v.permission_version=:permission AND v.status=:status
                AND (:status!='active' OR (v.valid_from<=:now AND (v.valid_until IS NULL OR v.valid_until>:now)))
                AND NOT EXISTS (SELECT 1 FROM memory_tombstones ft CROSS JOIN memory_items f ON f.id=ft.memory_id
                    WHERE (ft.owner_id,ft.character_id)=(i.owner_id,i.character_id) AND (f.owner_id,f.character_id,f.subject_actor_id,f.topic)=
                          (i.owner_id,i.character_id,i.subject_actor_id,i.topic))
                AND EXISTS (SELECT 1 FROM memory_source_links l WHERE (l.owner_id,l.character_id,l.memory_id,l.version)=(i.owner_id,i.character_id,i.id,v.version))
                AND NOT EXISTS (
                    SELECT 1 FROM memory_source_links l JOIN memory_evidence e ON e.id=l.evidence_id
                    JOIN experience_sources x ON x.source_event_id=e.source_event_id
                    WHERE (l.owner_id,l.character_id,l.memory_id,l.version)=(i.owner_id,i.character_id,i.id,v.version) AND (e.permission_version<>:permission OR EXISTS (
                        SELECT 1 FROM memory_suppressed_turns s
                        WHERE (s.owner_id,s.character_id,s.operation)=(x.owner_id,x.character_id,x.operation)))
                )"""
        recall_gate = ""
        if automatic and self.memory.assisted:
            recall_gate = """AND (NOT EXISTS (SELECT 1 FROM assisted_versions av WHERE
                (av.memory_id,av.version)=(i.id,v.version)) OR EXISTS (SELECT 1 FROM eligible_assisted_recall ar WHERE
                (ar.memory_id,ar.version)=(i.id,v.version) AND ar.enabled=1 AND ar.recipient=:recipient
                AND ar.binding_hash=:recall_binding AND ar.permission_version=:permission))"""
        if context_only and exact is None:
            recall_gate += " AND i.topic NOT GLOB 'observation.*'"
        if self.memory.typed and owner_review:
            # The private owner list can include typed versions. Exclude an
            # unavailable ancestor before evaluating even a literal search.
            recall_gate += """ AND (i.topic NOT GLOB 'm2.*' OR NOT EXISTS (
                WITH RECURSIVE lineage(mid,rev) AS (
                    SELECT i.id,v.version
                    UNION SELECT d.parent_memory_id,d.parent_version FROM memory_dependencies d
                    JOIN lineage a ON (d.memory_id,d.version)=(a.mid,a.rev)
                    WHERE (d.owner_id,d.character_id)=(:owner,:character)
                )
                SELECT 1 FROM lineage a JOIN memory_versions pv ON (pv.memory_id,pv.version)=(a.mid,a.rev)
                JOIN memory_source_links sl ON (sl.memory_id,sl.version)=(a.mid,a.rev)
                JOIN memory_evidence pe ON pe.id=sl.evidence_id JOIN experience_sources x USING(source_event_id)
                JOIN conversation_turns q USING(operation) JOIN conversations c ON c.id=x.conversation_id
                WHERE pv.status<>'active' OR pv.permission_version<>:permission OR pe.permission_version<>:permission
                  OR c.state<>'active' OR q.withdrawn_at IS NOT NULL
                  OR EXISTS (SELECT 1 FROM memory_invalidations z WHERE (z.memory_id,z.version)=(a.mid,a.rev))
                  OR EXISTS (SELECT 1 FROM memory_tombstones z WHERE z.memory_id=a.mid)
                  OR EXISTS (SELECT 1 FROM memory_suppressed_turns z WHERE z.operation=x.operation)
            ))"""
        if self.memory.typed and not owner_review:
            from .typed_memory import TABLE
            for table in TABLE.values():
                recall_gate += f""" AND NOT EXISTS (SELECT 1 FROM {table} tv
                    WHERE (tv.owner_id,tv.character_id,tv.memory_id,tv.version)=
                          (i.owner_id,i.character_id,i.id,v.version))"""
        cursor = after or (None, None, None, None)
        eligible_limit = f"LIMIT {MAX_ELIGIBLE + 1}" if automatic else ""
        if metadata_only:
            select = "i.memory_type,i.topic,v.created_by"
            selection = "SELECT * FROM eligible LIMIT :limit"
        elif automatic:
            selection = "SELECT * FROM eligible"
        else:
            selection = """
            , ranked AS (
                SELECT *, CASE WHEN :keyword='' THEN 0 WHEN lower(content)=:keyword THEN -2 ELSE -1 END AS rank,
                       -valid_from AS time_rank,-version AS version_rank
                FROM eligible x WHERE (:keyword='' OR instr(lower(content),:keyword)>0)
                  AND (:context_only=0 OR x.memory_type NOT IN ('reflection','model') OR NOT EXISTS (
                      SELECT 1 FROM eligible f WHERE f.memory_type='fact'
                        AND (f.subject_actor_id,f.topic)=(x.subject_actor_id,x.topic)))
            )
            SELECT * FROM ranked
            WHERE :rank IS NULL OR (rank,time_rank,id,version_rank)>(:rank,:time_rank,:id,:version_rank)
            ORDER BY rank,time_rank,id,version_rank LIMIT :limit
        """
        return self.db.execute(f"""
            WITH eligible AS MATERIALIZED (
                SELECT {select}
                FROM memory_items i JOIN memory_versions v
                  ON (v.owner_id,v.character_id,v.memory_id)=(i.owner_id,i.character_id,i.id)
                LEFT JOIN memory_tombstones t ON (t.owner_id,t.character_id,t.memory_id)=(i.owner_id,i.character_id,i.id)
                WHERE (i.owner_id,i.character_id,i.visibility_scope)=(:owner,:character,:visibility)
                  AND (:memory_id IS NULL OR (i.id,v.version)=(:memory_id,:memory_version))
                  AND (:subject IS NULL OR i.subject_actor_id=:subject)
                  AND (:kind IS NULL OR i.memory_type=:kind)
                  AND (:automatic=0 OR i.memory_type IN ('fact','summary'))
                  AND (:start IS NULL OR v.valid_until IS NULL OR v.valid_until>:start)
                  AND (:end IS NULL OR v.valid_from<:end)
                  AND {lifecycle} {recall_gate}
                {eligible_limit}
            ) {selection}
        """, {"owner": scope[0], "character": scope[1], "permission": permission, "subject": subject,
              "kind": kind, "keyword": keyword, "status": status, "visibility": visibility,
              "start": start, "end": end, "now": timestamp, "limit": limit, "context_only": context_only,
              "memory_id": exact[0] if exact else None, "memory_version": exact[1] if exact else None,
              "recipient": recipient, "recall_binding": recall_binding,
              "automatic": automatic,
              **dict(zip(("rank", "time_rank", "id", "version_rank"), cursor))}).fetchall()


class MemoryProjection:
    """Read-only Context integration seam. Core does not auto-inject its output."""

    def __init__(self, conversations, retrieval):
        self.conversations = conversations
        self.retrieval = retrieval

    def revision(self, scope):
        return self.retrieval.db.execute("""
            SELECT coalesce(max(seq),0) FROM memory_reviews WHERE (owner_id,character_id)=(?,?)
        """, scope).fetchone()[0]

    def approved(self, scope, permission_version, subject, memory_id, version, *, timestamp=None, metadata_only=False):
        """Exact role-level version for another local cognitive use. The caller grants that use."""
        actual, permission = self.retrieval.memory.access(scope[1])
        if actual != scope or permission != permission_version:
            raise Rejected("evidence_unavailable")
        rows = self.retrieval.query(scope, permission, subject, None, "", "active", VISIBILITY, None, None,
                                    now_ms() if timestamp is None else timestamp, None, 1, True,
                                    exact=(memory_id, version), metadata_only=metadata_only)
        if not rows or rows[0]["memory_type"] not in ("fact", "summary"):
            raise Rejected("evidence_unavailable")
        return dict(rows[0])

    def relevant(self, scope, permission, subject, terms, timestamp, *, recipient=None, recall_binding=None,
                 dependencies=None):
        if not terms:
            return []
        actual = self.retrieval.memory.access(scope.character_id)
        if actual != (scope[:2], permission) or not self.conversations.active(scope):
            raise Rejected("evidence_unavailable")
        # The eligible-row cap bounds ranking work. The VM cap also bounds work
        # finding eligible rows in a large, sparse or mostly invalid collection.
        db = self.retrieval.db
        steps = 0

        def stop_at_budget():
            nonlocal steps
            steps += 1000
            return steps >= VM_BUDGET

        db.set_progress_handler(stop_at_budget, 1000)
        try:
            rows = self.retrieval.query(scope[:2], permission, subject, None, "", "active", VISIBILITY, None, None,
                                        timestamp, None, 5, True, automatic=True, recipient=recipient,
                                        recall_binding=recall_binding)
            if terms.progress and len(rows) <= MAX_ELIGIBLE:
                from . import narrative, progress_dialogue, progress_event, shared_scene, visit
                query = terms.progress
                if query.field == "visit":
                    return visit.select(db, scope, subject, query, rows, dependencies)
                if query.field == "occasion":
                    return progress_event.occasion(db, scope, subject, query, rows, timestamp, dependencies)
                if query.field in ("narrative", "speaker", "decision"):
                    result = narrative.resolve(db, scope, subject, query, rows, timestamp, dependencies)
                    if result is not None:
                        if not query.root and query.field != "narrative" and progress_event.select(query, rows, timestamp):
                            return []
                        return result
                    if query.field == "narrative":
                        return []
                if terms.progress.field == "scene":
                    if dependencies is None:
                        return []
                    active = db.execute("""
                        SELECT i.id, i.topic, v.version FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
                        WHERE (i.owner_id,i.character_id,i.subject_actor_id)=(?,?,?)
                        AND v.status='active' AND i.topic GLOB 'interaction.progress.scene.*'
                        AND NOT EXISTS (SELECT 1 FROM memory_tombstones t
                                        WHERE (t.owner_id,t.character_id,t.memory_id)=(i.owner_id,i.character_id,i.id))
                        LIMIT ?
                        """, (*scope[:2], subject, MAX_ELIGIBLE + 1)).fetchall()
                    if len(active) > MAX_ELIGIBLE:
                        return []
                    return shared_scene.select(terms.progress, rows, dependencies, active)
                if terms.progress.cue or terms.progress.root:
                    if dependencies is None:
                        return []
                    return progress_dialogue.resolve(db, scope, subject, terms.progress, rows, timestamp, dependencies)
                chosen = progress_event.select(terms.progress, rows, timestamp)
                if not chosen or terms.progress.field != "balance":
                    return chosen
                # A hidden later update is a barrier, never a source. Do not
                # resurrect yesterday's balance when today's grant is revoked.
                last = chosen[0]
                unit = progress_event.parse(last["content"]).unit
                day = terms.progress.day
                if day is not None:
                    # Midnight in the local calendar, including DST changes.
                    date = datetime.fromtimestamp(last["received_at"] / 1000).date()
                    end = int(datetime.combine(date + timedelta(days=1), datetime.min.time()).timestamp() * 1000)
                else:
                    end = 2**63 - 1
                newer = db.execute("""
                    SELECT 1 FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
                    WHERE (i.owner_id,i.character_id,i.subject_actor_id)=(?,?,?) AND i.id<>?
                    AND v.status='active' AND v.received_at>=? AND v.received_at<? AND i.topic GLOB ?
                    AND i.topic NOT GLOB 'interaction.progress.plan.*' LIMIT 1
                    """, (*scope[:2], subject, last["id"], last["received_at"], end,
                          f"{progress_event.TOPIC}.*.{unit}.*")).fetchone()
                if newer:
                    return []
                linked_account = last["topic"].startswith(f"{progress_event.TOPIC}.linked.")
                if linked_account and dependencies is None:
                    return []
                if dependencies is not None and (day is None or linked_account):
                    # With a single starting point, keep the thread even if the
                    # user never needed to clarify. Adjacency still matters.
                    roots = [r for r in rows if r["topic"].startswith(
                        f"{progress_event.TOPIC}.balance.{unit}.")]
                    if len(roots) == 1:
                        query = replace(terms.progress, root=roots[0]["id"])
                        linked = progress_dialogue.resolve(db, scope, subject, query, rows, timestamp, dependencies)
                        return linked if linked == chosen else []
                return [] if linked_account else chosen
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_INTERRUPT or steps < VM_BUDGET:
                raise
            return []
        finally:
            db.set_progress_handler(None, 0)
            self.last_recall_vm_steps_floor1000 = steps
        # Never rank a partial eligible set. Oversized scopes omit optional recall.
        if len(rows) > MAX_ELIGIBLE:
            return []
        ranked = []
        for row in rows:
            score = terms.score(row["topic"], row["content"], received_at=row["received_at"], now=timestamp)
            if score:
                ranked.append((-score, -row["valid_from"], row["id"], -row["version"], row))
        if terms.event and len(ranked) != 1:
            return []  # Multiple approved names for the activity need clarification.
        return [entry[-1] for entry in sorted(ranked)[:5]]

    def invalidations(self, scope, permission, subject, memory_id, version, timestamp):
        reasons = tuple(row[0] for row in self.retrieval.db.execute("""
            SELECT DISTINCT CASE
                WHEN i.reason='superseded' AND EXISTS (
                    SELECT 1 FROM memory_versions v
                    WHERE (v.owner_id,v.character_id,v.memory_id,v.version)=(i.owner_id,i.character_id,i.memory_id,i.version+1)
                      AND v.change_reason='user_correction') THEN 'corrected'
                ELSE i.reason END AS reason
            FROM memory_invalidations i WHERE (i.owner_id,i.character_id,i.memory_id,i.version)=(?,?,?,?)
            ORDER BY reason
        """, (*scope, memory_id, version)))
        if reasons:
            return reasons
        try:
            from .typed_memory import closure, version_kind
            memory = self.retrieval.memory
            if version_kind(memory, scope, memory_id, version):
                if memory.access(scope[1]) != (scope, permission) or subject != memory.owner_actor():
                    return ("evidence_unavailable",)
                closure(memory, scope, permission, memory_id, version, at=timestamp)
            else:
                self.approved(scope, permission, subject, memory_id, version, timestamp=timestamp)
        except Rejected:
            return ("evidence_unavailable",)
        return ()

    def superseded_turn(self, scope, operation):
        # The original user statement remains authoritative history. The preview
        # excludes cited turns whose fact was explicitly corrected later.
        # Start at the exact turn. Without statistics SQLite may walk every
        # link for the character once per history reference.
        return self.retrieval.db.execute("""
            SELECT 1 FROM experience_sources x INDEXED BY experience_sources_operation
            CROSS JOIN memory_evidence e USING(owner_id,character_id,source_event_id)
            CROSS JOIN memory_source_links l INDEXED BY memory_links_evidence
              ON (l.owner_id,l.character_id,l.evidence_id)=(e.owner_id,e.character_id,e.id)
            CROSS JOIN memory_versions v ON (v.owner_id,v.character_id,v.memory_id,v.version)=
                                      (l.owner_id,l.character_id,l.memory_id,l.version+1)
            WHERE (x.owner_id,x.character_id,x.conversation_id,x.operation)=(?,?,?,?)
              AND v.change_reason='user_correction' LIMIT 1
        """, (*scope, operation)).fetchone() is not None

    def build(self, scope, subject, permission_version, *, keyword="", limit=5):
        if not self.conversations.active(scope):
            raise Rejected("archived")
        actual, permission = self.retrieval.memory.access(scope.character_id)
        if actual != (scope.owner_id, scope.character_id) or permission_version != permission:
            raise Rejected("evidence_unavailable")
        if not isinstance(subject, str) or not subject or type(limit) is not int or not 1 <= limit <= 5:
            raise Rejected("invalid_request")
        # Filter an explicit Subject before ranking, even if this role has several subjects.
        result = self.retrieval.search(scope.character_id, {"subject_actor_id": subject, "keyword": keyword},
                                       None, limit, context_only=True)
        return {"projection_version": 1, "permission_version": permission, "character_id": scope.character_id,
                "conversation_id": scope.conversation_id, "subject_actor_id": subject,
                "items": [{"memory_id": row["id"], "version": row["version"], "memory_type": row["memory_type"],
                           "content": row["content"], "evidence_refs": row["evidence_refs"]}
                          for row in result["items"]]}
