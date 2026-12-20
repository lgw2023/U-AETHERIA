-- The same eligibility relation is used by the index, Core and the last HTTP read.
-- Raw history cannot substitute for a denied, pending, replaced or forgotten card.
SELECT x.source_event_id, x.conversation_id, x.operation, x.history_seq, x.received_at,
       h.content, n.source_hash, g.binding_hash
FROM cognition_scopes s
JOIN continuous_grants g ON g.scope_id=s.id AND g.enabled=1
JOIN characters a ON (a.owner_id,a.id,a.permission_version)=(s.owner_id,s.character_id,s.permission_version)
JOIN conversations dst ON (dst.id,dst.version,dst.context_generation)=
                          (s.conversation_id,s.conversation_version,s.context_generation)
JOIN experience_sources x ON (x.owner_id,x.character_id,x.actor_id)=(s.owner_id,s.character_id,s.actor_id)
JOIN memory_inbox n ON n.source_event_id=x.source_event_id
JOIN continuous_grants original ON original.id=n.grant_id AND original.binding_hash=g.binding_hash
JOIN cognition_scopes src ON (src.id,src.owner_id,src.character_id,src.permission_version)=
                             (n.scope_id,s.owner_id,s.character_id,s.permission_version)
JOIN conversations c ON (c.id,c.version,c.context_generation)=
                        (src.conversation_id,src.conversation_version,src.context_generation)
JOIN conversation_turns q ON (q.operation,q.context_generation)=(x.operation,c.context_generation)
JOIN turns t ON t.operation=x.operation
JOIN conversation_history h ON h.seq=x.history_seq AND h.kind='user'
WHERE (s.owner_id,s.character_id,s.conversation_id,s.permission_version)=(?,?,?,?)
  AND g.binding_hash=? AND g.starts_at<=? AND (g.expires_at=0 OR g.expires_at>?)
  AND json_extract(g.binding,'$.continuity')='owner_history_v1'
  AND s.mode='local' AND dst.state='active' AND c.state='active' AND a.state='active'
  AND c.id=x.conversation_id AND c.id<>dst.id AND dst.context_generation=1
  AND t.state='completed' AND q.withdrawn_at IS NULL AND n.state IN ('pending','running','done')
  AND NOT EXISTS (SELECT 1 FROM memory_suppressed_turns z WHERE z.operation=x.operation)
  AND NOT EXISTS (SELECT 1 FROM memory_evidence e WHERE e.source_event_id=x.source_event_id)
