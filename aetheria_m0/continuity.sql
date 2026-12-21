-- The same eligibility relation is used by the index, Core and the last HTTP read.
-- An ordinary pending claim does not consume the separate original-history grant.
WITH access(owner,actor,destination,permission,binding,now,expiry) AS (VALUES (?,?,?,?,?,?,?))
SELECT x.source_event_id, x.conversation_id, x.operation, x.history_seq, x.received_at,
       h.content, n.source_hash, g.binding_hash, consent.result AS dialogue,
       (SELECT group_concat(content, char(10)) FROM
          (SELECT content FROM conversation_history WHERE operation=x.operation AND kind='assistant' ORDER BY seq)) AS reply
FROM access clock JOIN cognition_scopes s
JOIN continuous_grants g ON g.scope_id=s.id AND g.enabled=1
JOIN characters a ON (a.owner_id,a.id,a.permission_version)=(s.owner_id,s.character_id,s.permission_version)
JOIN conversations dst ON (dst.id,dst.version,dst.context_generation)=
                          (s.conversation_id,s.conversation_version,s.context_generation)
JOIN experience_sources x ON (x.owner_id,x.character_id,x.actor_id)=(s.owner_id,s.character_id,s.actor_id)
LEFT JOIN proactive_receipts consent ON consent.owner_id=s.owner_id AND consent.character_id=s.character_id
    AND consent.request_key='m4/'||s.character_id||'/dialogue'
    AND json_extract(consent.result,'$.purpose')='paired_history_v2'
    AND json_extract(consent.result,'$.binding')=g.binding_hash
    AND json_extract(consent.result,'$.permission')=s.permission_version
LEFT JOIN memory_inbox n ON n.source_event_id=x.source_event_id
LEFT JOIN continuous_grants original ON original.id=n.grant_id
LEFT JOIN cognition_scopes src ON src.id=n.scope_id
JOIN conversations c ON c.id=x.conversation_id
JOIN conversation_turns q ON (q.operation,q.context_generation)=(x.operation,c.context_generation)
JOIN turns t ON t.operation=x.operation
JOIN conversation_history h ON h.seq=x.history_seq AND h.kind='user'
WHERE (s.owner_id,s.character_id,s.conversation_id,s.permission_version)=(clock.owner,clock.actor,clock.destination,clock.permission)
  AND g.binding_hash=clock.binding AND g.starts_at<=clock.now AND (g.expires_at=0 OR g.expires_at>clock.expiry)
  AND json_extract(g.binding,'$.continuity')='owner_history_v1'
  AND s.mode='local' AND dst.state='active' AND c.state='active' AND a.state='active'
  AND c.id=x.conversation_id AND dst.context_generation=1
  AND t.state='completed' AND q.withdrawn_at IS NULL AND (
    ((n.state IN ('pending','running','done') OR (n.state='dialogue' AND consent.result IS NOT NULL))
     AND original.binding_hash IN (g.binding_hash,json_extract(g.binding,'$.history_parent'))
     AND (src.owner_id,src.character_id,src.permission_version)=(s.owner_id,s.character_id,s.permission_version)
     AND (c.id,c.version,c.context_generation)=(src.conversation_id,src.conversation_version,src.context_generation))
    OR (consent.result IS NOT NULL AND n.source_event_id IS NULL AND c.context_generation=1
        AND (x.history_seq<=json_extract(consent.result,'$.through') OR EXISTS (
            SELECT 1 FROM cognition_scopes entitled JOIN continuous_grants eg ON eg.scope_id=entitled.id
            WHERE entitled.conversation_id=c.id AND eg.after_seq<x.history_seq AND eg.binding_hash=g.binding_hash
              AND entitled.permission_version=s.permission_version AND entitled.conversation_version=c.version))
        AND NOT EXISTS (SELECT 1 FROM cognition_scopes old JOIN continuous_grants og ON og.scope_id=old.id
            WHERE old.conversation_id=c.id AND og.after_seq<x.history_seq AND og.binding_hash<>g.binding_hash)
        AND NOT EXISTS (SELECT 1 FROM cognition_opportunities o WHERE o.source_event_id=x.source_event_id
                        AND o.status IN ('ignored','revoked')))
  )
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
