// Exercise only the scoped, preloaded fetch gate with synthetic Core admissions.
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync } from 'node:fs'
import { DatabaseSync } from 'node:sqlite'
import { admit } from '../../aetheria_m0/live_transport.mjs'
import { watchExtraction } from '../../aetheria_m0/extraction_transport.mjs'
import { watchProactive } from '../../aetheria_m0/proactive_transport.mjs'

const [mode, instruction, approved] = process.argv.slice(2)
const env = process.env
const text = mode === 'input' ? approved + ' extra' : approved
const address = env.DEEPSEEK_BASE_URL + '/v1/messages'
const body = { model: env.AETHERIA_LIVE_MODEL, max_tokens: Number(env.AETHERIA_LIVE_TOKENS), stream: true,
  messages: [{ role: 'user', content: [{ type: 'text', text }] }] }
const options = { method: 'POST', headers: { 'x-api-key': env[env.AETHERIA_LIVE_REF] } }
if (env.AETHERIA_EXTRACTION_REQUEST) await watchExtraction()
else await watchProactive()
admit(text, instruction, async () => mode !== 'source', Date.now() + (mode === 'expired' ? -10 : 1800))
if (mode === 'tool') body.tools = [{ name: 'unapproved' }]
if (mode === 'extra_block') body.messages[0].content.push({ type: 'text', text: 'unapproved' })
if (mode === 'extra_message') body.messages.push({ role: 'user', content: [{ type: 'text', text: 'unapproved' }] })
if (mode === 'model') body.model += '-changed'
if (mode === 'tokens') ++body.max_tokens
if (mode === 'key') options.headers['x-api-key'] += '-wrong'
if (mode === 'key_binding') options.headers['x-api-key'] = env[env.AETHERIA_LIVE_REF] += '-rotated'
if (mode === 'revision') writeFileSync(env.AETHERIA_LIVE_CONFIG, readFileSync(env.AETHERIA_LIVE_CONFIG) + ' ')
if (mode === 'attempt') env.AETHERIA_SPIKE_SESSION += 'wrong'
if (mode === 'fence') {
  const db = new DatabaseSync(env.AETHERIA_CONTEXT_DATABASE)
  if (env.AETHERIA_EXTRACTION_REQUEST) db.exec("UPDATE extraction_grants SET enabled=0")
  else db.exec("UPDATE proactive_events SET status='suppressed',outcome='fixture_revoked'")
  db.close()
}
options.body = JSON.stringify(body)
const send = () => fetch(mode === 'address' ? address + '/other' : address, options)
if (mode === 'once') {
  const response = await send()
  assert.equal(response.status, 200)
  await response.text()
  await assert.rejects(send(), /unapproved_request/)
} else {
  await assert.rejects(send())
}
