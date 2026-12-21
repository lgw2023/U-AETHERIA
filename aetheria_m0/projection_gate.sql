-- Downstream use only. Keep the underlying evidence available to local
-- management, including unlock and rollback. Never depend on a live grant.
WITH scope(owner,actor) AS (VALUES (?,?)),
latest AS (
  SELECT e.*,row_number() OVER (PARTITION BY entry_id ORDER BY version DESC) AS n
  FROM scope JOIN persona_entries e ON (e.owner_id,e.character_id)=(owner,actor)
),
blocked AS (
  SELECT c.reason FROM latest e JOIN evolution_candidates c ON c.id=e.candidate_id
  LEFT JOIN persona_locks l USING(owner_id,character_id,field_id)
  WHERE e.n=1 AND (e.state='withdrawn' OR e.locked OR l.locked OR json_extract(c.reason,'$.suspended'))
)
SELECT value AS source FROM blocked, json_each(reason,'$.support')
UNION SELECT json_extract(value,'$.source') FROM blocked, json_each(reason,'$.contrasts')
UNION SELECT x.source_event_id FROM scope JOIN memory_suppressed_turns s
  ON (s.owner_id,s.character_id)=(owner,actor) JOIN experience_sources x USING(operation)
UNION SELECT x.source_event_id FROM scope JOIN conversation_turns q
  ON (q.owner_id,q.character_id)=(owner,actor) JOIN experience_sources x USING(operation)
  WHERE q.withdrawn_at IS NOT NULL
UNION SELECT j.value FROM scope JOIN proactive_receipts p
  ON (p.owner_id,p.character_id)=(owner,actor) JOIN json_each(p.result,'$.blocked_sources') j
  WHERE p.request_key LIKE 'm4/'||actor||'/withdraw/%'
