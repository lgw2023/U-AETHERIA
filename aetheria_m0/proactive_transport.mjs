// Private DSH process for one scheduled event. No transaction spans an await.
import { createHash, createHmac } from 'node:crypto'
import { readFileSync } from 'node:fs'

let watch

export async function watchProactive() {
  if (watch || !process.env.AETHERIA_PROACTIVE_EVENT) throw Error('unapproved_request')
  const { DatabaseSync } = await import('node:sqlite')
  const db = new DatabaseSync(process.env.AETHERIA_CONTEXT_DATABASE)
  // Core subsequently validates the live A12 evidence and renewable surface in one event-loop turn.
  watch = { db, version: db.prepare('PRAGMA data_version').get().data_version, started: performance.now(), wall: Date.now() }
}

export function sendProactive(url, options, payload, admission, transport) {
  if (!watch) throw Error('unapproved_request')
  const { db, version, started, wall } = watch
  watch = undefined
  try {
    db.exec('BEGIN IMMEDIATE')
    const env = process.env
    const row = db.prepare(`
      SELECT a.input_hash,a.categories,a.grant_id,g.binding,g.fields,d.salt,e.expires_at
      FROM proactive_attempts a JOIN proactive_events e USING(event_id)
      JOIN proactive_grants g USING(grant_id)
      JOIN proactive_settings s ON (s.owner_id,s.character_id)=(a.owner_id,a.character_id)
      JOIN characters c ON c.id=a.character_id JOIN conversations v ON v.id=a.conversation_id, proactive_domain d
      WHERE a.event_id=? AND a.attempt_id=? AND e.status='pending' AND e.message IS NULL
        AND a.generation='generating' AND a.sent_at IS NULL AND e.content_mode='model'
        AND s.enabled=1 AND s.content_mode='model' AND s.grant_id=g.grant_id AND s.version=a.settings_version
        AND (e.owner_id,e.character_id,e.conversation_id,e.surface_id)=(a.owner_id,a.character_id,a.conversation_id,a.surface_id)
        AND c.permission_version=a.permission_version AND v.version=a.conversation_version
        AND c.state='active' AND v.state='active' AND v.context_generation=a.context_generation
        AND NOT EXISTS(SELECT 1 FROM queue)
        AND NOT EXISTS(SELECT 1 FROM turns WHERE state IN ('dispatching','running','cancelling'))
    `).get(env.AETHERIA_PROACTIVE_EVENT, env.AETHERIA_SPIKE_SESSION)
    const hash = value => createHash('sha256').update(value).digest('hex')
    if (!row || process.ppid !== Number(env.AETHERIA_PROACTIVE_PARENT) || db.prepare('PRAGMA data_version').get().data_version !== version ||
        Date.now() >= Math.min(row.expires_at, admission.deadline) || performance.now() - started > 2000 ||
        hash(readFileSync(env.AETHERIA_LIVE_CONFIG)) !== env.AETHERIA_LIVE_REVISION ||
        hash(admission.context + '\0' + admission.text) !== row.input_hash) throw Error('unapproved_request')
    const binding = JSON.parse(row.binding)
    const config = JSON.parse(readFileSync(env.AETHERIA_LIVE_CONFIG))
    const input = JSON.parse(admission.text)
    const categories = JSON.parse(row.categories)
    const fields = JSON.parse(row.fields)
    if (binding.messages_url !== String(url) || binding.provider !== config.provider || binding.model !== payload.model ||
        binding.route_revision !== env.AETHERIA_LIVE_REVISION || binding.max_tokens !== payload.max_tokens ||
        binding.credential_target.credential_ref !== env.AETHERIA_LIVE_REF ||
        binding.credential_source !== (env.AETHERIA_KEYCHAIN_TARGET === undefined ? 'environment' : 'keychain') ||
        binding.credential_generation !== (env.AETHERIA_KEYCHAIN_GENERATION ?? '') ||
        createHmac('sha256', row.salt).update(env[env.AETHERIA_LIVE_REF]).digest('hex') !== binding.credential_tag ||
        input.trigger !== 'scheduled_check_in' || typeof input.language !== 'string' || typeof input.display_name !== 'string' ||
        Object.keys(input).some(k => !['trigger','language','display_name','persona'].includes(k)) ||
        ('persona' in input && (!config.data_categories.includes('approved_character_persona') ||
          !Array.isArray(input.persona) || input.persona.length > 2 || input.persona.some(item =>
            !['expression_style','interaction_preference'].includes(item.field) || !fields.includes(item.field) ||
            !categories.includes(item.field) || Object.keys(item).sort().join(',') !== 'field,scene,value'))))
      throw Error('route_mismatch')
    db.prepare('UPDATE proactive_attempts SET sent_at=? WHERE attempt_id=?').run(Date.now(), env.AETHERIA_SPIKE_SESSION)
    // A completed revocation wins the writer lock. Once fetch accepts, revocation fences later delivery.
    const elapsed = performance.now() - started
    if (Math.max(Date.now(), wall + elapsed) >= admission.deadline || elapsed > 2000) throw Error('unapproved_request')
    const response = transport(url, options)
    db.exec('COMMIT')
    return response
  } finally { db.close() }
}
