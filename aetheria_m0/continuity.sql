-- The same eligibility relation is used by the index, Core and the last HTTP read.
-- An ordinary pending claim does not consume the separate original-history grant.
WITH access(owner,actor,destination,permission,binding,now,expiry) AS (VALUES (?,?,?,?,?,?,?))
SELECT x.source_event_id, x.conversation_id, x.operation, x.history_seq, x.received_at,
       h.content, n.source_hash, g.binding_hash
FROM access clock JOIN cognition_scopes s
JOIN continuous_grants g ON g.scope_id=s.id AND g.enabled=1
JOIN characters a ON (a.owner_id,a.id,a.permission_version)=(s.owner_id,s.character_id,s.permission_version)
JOIN conversations dst ON (dst.id,dst.version,dst.context_generation)=
                          (s.conversation_id,s.conversation_version,s.context_generation)
JOIN experience_sources x ON (x.owner_id,x.character_id,x.actor_id)=(s.owner_id,s.character_id,s.actor_id)
JOIN memory_inbox n ON n.source_event_id=x.source_event_id
JOIN continuous_grants original ON original.id=n.grant_id AND original.binding_hash IN
    (g.binding_hash,json_extract(g.binding,'$.history_parent'))
JOIN cognition_scopes src ON (src.id,src.owner_id,src.character_id,src.permission_version)=
                             (n.scope_id,s.owner_id,s.character_id,s.permission_version)
JOIN conversations c ON (c.id,c.version,c.context_generation)=
                        (src.conversation_id,src.conversation_version,src.context_generation)
JOIN conversation_turns q ON (q.operation,q.context_generation)=(x.operation,c.context_generation)
JOIN turns t ON t.operation=x.operation
JOIN conversation_history h ON h.seq=x.history_seq AND h.kind='user'
WHERE (s.owner_id,s.character_id,s.conversation_id,s.permission_version)=(clock.owner,clock.actor,clock.destination,clock.permission)
  AND g.binding_hash=clock.binding AND g.starts_at<=clock.now AND (g.expires_at=0 OR g.expires_at>clock.expiry)
  AND json_extract(g.binding,'$.continuity')='owner_history_v1'
  AND s.mode='local' AND dst.state='active' AND c.state='active' AND a.state='active'
  AND c.id=x.conversation_id AND dst.context_generation=1
  AND t.state='completed' AND q.withdrawn_at IS NULL AND n.state IN ('pending','running','done')
  AND NOT EXISTS (SELECT 1 FROM memory_suppressed_turns z WHERE z.operation=x.operation)
  AND NOT EXISTS (
      SELECT 1 FROM memory_evidence e WHERE e.source_event_id=x.source_event_id AND (
        e.permission_version<>s.permission_version
        OR NOT EXISTS (SELECT 1 FROM candidate_sources l WHERE l.evidence_id=e.id)
        OR EXISTS (
          SELECT 1 FROM candidate_sources l JOIN memory_candidates k ON k.id=l.candidate_id
          WHERE l.evidence_id=e.id AND (k.sensitivity<>'ordinary' OR k.status='rejected'
            OR (k.status='accepted' AND NOT EXISTS (
              SELECT 1 FROM memory_source_links link JOIN eligible_assisted_recall ar USING(memory_id,version)
              JOIN memory_versions v USING(memory_id,version)
              WHERE link.evidence_id=e.id AND link.memory_id=k.memory_id
                AND ar.recipient=json_extract(g.binding,'$.chat_recipient')
                AND ar.binding_hash=json_extract(g.binding,'$.chat_binding')
                AND NOT EXISTS (SELECT 1 FROM memory_invalidations i WHERE i.memory_id=v.memory_id AND i.version=v.version)
                AND NOT EXISTS (SELECT 1 FROM memory_version_policy p WHERE p.memory_id=v.memory_id AND p.version=v.version AND p.denied=1)
                AND v.valid_from<=clock.now AND (v.valid_until IS NULL OR v.valid_until>clock.now)))))
        OR EXISTS (SELECT 1 FROM memory_batch_items b WHERE b.evidence_id=e.id AND b.decision='duplicate')
      )
  )
