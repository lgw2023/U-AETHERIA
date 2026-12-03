// The isolated SDK transport holds the SQLite writer only until fetch accepts.
import { createHash, createHmac } from 'node:crypto'
import { readFileSync } from 'node:fs'

let watch
export async function watchExtraction() {
  if (watch || !(process.env.AETHERIA_EXTRACTION_REQUEST || process.env.AETHERIA_REFLECTION_REQUEST || process.env.AETHERIA_CONTINUOUS_REQUEST)) throw Error('unapproved_request')
  const { DatabaseSync } = await import('node:sqlite')
  const db = new DatabaseSync(process.env.AETHERIA_CONTEXT_DATABASE)
  db.exec('PRAGMA busy_timeout=1000')
  watch = { db, version: db.prepare('PRAGMA data_version').get().data_version, started: performance.now() }
}

export function sendExtraction(url, options, payload, admission, transport) {
  if (!watch) throw Error('unapproved_request')
  const { db, version, started } = watch
  watch = undefined
  try {
    db.exec('BEGIN IMMEDIATE')
    const env = process.env
    const reflection = Boolean(env.AETHERIA_REFLECTION_REQUEST)
    const reflectionSQL = `
      SELECT a.*,g.binding,d.salt FROM reflection_attempts a JOIN reflection_grants g ON g.id=a.grant_id,
      proactive_domain d WHERE a.request_key=? AND a.attempt_id=? AND g.enabled=1
      AND a.status='admitted' AND a.sent_at IS NULL AND (a.expires_at IS NULL OR a.expires_at>?)
      AND NOT EXISTS(SELECT 1 FROM queue)
      AND NOT EXISTS(SELECT 1 FROM turns WHERE state IN ('dispatching','running','cancelling'))`
    // Core validates all frozen dependencies after watch and before admit. data_version
    // rejects every intervening commit, including lock changes without a new PersonaVersion.
    const continuous = Boolean(env.AETHERIA_CONTINUOUS_REQUEST)
    const continuousSQL = `
      SELECT a.*,o.source_hash,h.content,g.binding,d.salt FROM continuous_attempts a
      JOIN cognition_opportunities o USING(source_event_id) JOIN continuous_grants g ON g.id=a.grant_id AND g.id=o.grant_id
      JOIN cognition_scopes s ON s.id=g.scope_id AND s.id=o.scope_id
      JOIN experience_sources x USING(source_event_id) JOIN conversation_history h ON h.seq=x.history_seq
      JOIN turns t ON t.operation=x.operation JOIN conversation_turns q ON q.operation=t.operation
      JOIN conversations v ON v.id=s.conversation_id JOIN characters c ON c.id=s.character_id, proactive_domain d
      WHERE a.request_key=? AND a.attempt_id=? AND a.status='admitted' AND a.sent_at IS NULL
      AND g.enabled=1 AND s.mode='local' AND o.status='admitted' AND o.kind='owner_fact'
      AND ? BETWEEN max(g.starts_at,o.created_at) AND min(g.expires_at,o.expires_at)-1
      AND c.state='active' AND v.state='active' AND s.permission_version=c.permission_version
      AND s.context_generation=v.context_generation AND s.conversation_version=v.version
      AND t.state='completed' AND q.withdrawn_at IS NULL AND h.kind='user' AND x.actor_id=s.actor_id
      AND (x.owner_id,x.character_id,x.conversation_id)=(s.owner_id,s.character_id,s.conversation_id)
      AND NOT EXISTS(SELECT 1 FROM queue)
      AND NOT EXISTS(SELECT 1 FROM turns WHERE state IN ('running','dispatching','cancelling'))
      AND NOT EXISTS(SELECT 1 FROM memory_suppressed_turns b WHERE b.operation=x.operation)`
    const row = continuous ? db.prepare(continuousSQL).get(env.AETHERIA_CONTINUOUS_REQUEST,
        env.AETHERIA_SPIKE_SESSION, Date.now()) : reflection ? db.prepare(reflectionSQL).get(env.AETHERIA_REFLECTION_REQUEST,
        env.AETHERIA_SPIKE_SESSION, Date.now()) : db.prepare(`
      SELECT a.*, h.content, g.binding, d.salt FROM extraction_attempts a
      JOIN extraction_grants g ON g.id=a.grant_id AND g.enabled=1
      JOIN experience_sources x USING(source_event_id) JOIN conversation_history h ON h.seq=x.history_seq
      JOIN turns t ON t.operation=x.operation JOIN conversation_turns q ON q.operation=t.operation
      JOIN actors u ON u.id=x.actor_id JOIN conversations v ON v.id=a.conversation_id
      JOIN characters c ON c.id=a.character_id, proactive_domain d
      WHERE a.request_key=? AND a.attempt_id=? AND a.status='admitted' AND a.sent_at IS NULL
        AND (x.owner_id,x.character_id,x.conversation_id)=(a.owner_id,a.character_id,a.conversation_id)
        AND (g.owner_id,g.character_id)=(a.owner_id,a.character_id) AND h.kind='user' AND u.kind='owner'
        AND t.state='completed' AND q.withdrawn_at IS NULL AND c.permission_version=a.permission_version
        AND v.version=a.conversation_version AND v.context_generation=a.context_generation
        AND c.state='active' AND v.state='active'
        AND NOT EXISTS (SELECT 1 FROM memory_suppressed_turns s WHERE s.operation=x.operation)
        AND NOT EXISTS (SELECT 1 FROM memory_evidence e LEFT JOIN memory_extractions l ON l.evidence_id=e.id
          LEFT JOIN assisted_results r ON r.evidence_id=e.id WHERE e.source_event_id=x.source_event_id
          AND (e.permission_version<>a.permission_version OR l.candidate_id IS NOT NULL OR r.attempt_id IS NOT NULL))
        AND NOT EXISTS (SELECT 1 FROM role_observations o JOIN memory_evidence e ON e.id=o.evidence_id
                        WHERE e.source_event_id=x.source_event_id)
        AND NOT EXISTS (SELECT 1 FROM queue)
        AND NOT EXISTS (SELECT 1 FROM turns WHERE state IN ('dispatching','running','cancelling'))
        AND (SELECT count(*) FROM extraction_attempts b JOIN extraction_grants h ON h.id=b.grant_id
             WHERE h.budget_id=g.budget_id)<=g.max_calls
    `).get(env.AETHERIA_EXTRACTION_REQUEST,env.AETHERIA_SPIKE_SESSION)
    const hash = value => createHash('sha256').update(value).digest('hex')
    if (!row || process.ppid !== Number(continuous ? env.AETHERIA_CONTINUOUS_PARENT : reflection ? env.AETHERIA_REFLECTION_PARENT : env.AETHERIA_EXTRACTION_PARENT) ||
        version !== db.prepare('PRAGMA data_version').get().data_version ||
        hash(readFileSync(env.AETHERIA_LIVE_CONFIG)) !== env.AETHERIA_LIVE_REVISION ||
        (continuous && (hash(row.content) !== row.source_hash || row.content !== admission.text)) ||
        (!continuous && !reflection && (hash(row.content) !== row.source_hash || [...row.content].slice(row.start,row.end).join('') !== admission.text)) ||
        hash(admission.context + '\0' + admission.text) !== row.input_hash) throw Error('unapproved_request')
    if (!continuous) process.kill(row.renderer_pid, 0)
    const binding = JSON.parse(row.binding)
    if (binding.purpose !== (continuous ? 'continuous_memory' : reflection ? 'persona_reflection' : 'memory_extraction') || binding.messages_url !== String(url) ||
        binding.model !== payload.model || binding.route_revision !== env.AETHERIA_LIVE_REVISION ||
        binding.max_tokens !== payload.max_tokens || binding.credential_target.credential_ref !== env.AETHERIA_LIVE_REF ||
        binding.credential_source !== (env.AETHERIA_KEYCHAIN_TARGET === undefined ? 'environment' : 'keychain') ||
        binding.credential_generation !== (env.AETHERIA_KEYCHAIN_GENERATION ?? '') ||
        createHmac('sha256',row.salt).update(env[env.AETHERIA_LIVE_REF]).digest('hex') !== binding.credential_tag)
      throw Error('route_mismatch')
    db.prepare(continuous ? 'UPDATE continuous_attempts SET sent_at=? WHERE attempt_id=?' : reflection ? 'UPDATE reflection_attempts SET sent_at=? WHERE attempt_id=?' :
      'UPDATE extraction_attempts SET sent_at=? WHERE attempt_id=?').run(Date.now(),row.attempt_id)
    if (Date.now() >= admission.deadline || performance.now()-started > 2000) throw Error('unapproved_request')
    const response = transport(url,options)
    db.exec('COMMIT')
    return response
  } finally { db.close() }
}
