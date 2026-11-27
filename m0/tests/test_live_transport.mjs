import assert from 'node:assert/strict'
import test from 'node:test'
import { validateArchive } from '../../aetheria_m0/live_transport.mjs'

const doc = { version: 1, identity: { display_name: '测试', description: '', language: 'zh' }, turns: [] }
const field = { field: 'values', value: '求真', scene: '讨论时' }

test('persona is optional, bounded, unique and exact for both memory settings', () => {
  for (const memory of [false, true]) {
    validateArchive(doc, memory, false)
    validateArchive(doc, memory, true)
    validateArchive({ ...doc, persona: [field] }, memory, true)
    assert.throws(() => validateArchive({ ...doc, persona: [field] }, memory, false))
    for (const persona of [null, [], [field, field], Array(9).fill(field), [{ ...field, field: 'emotion' }],
      [{ ...field, origin: 'manual' }], [{ ...field, value: 3 }], [{ ...field, scene: {} }],
      [{ ...field, scene: ' ' }], [{ ...field, value: 'a\nb' }], [{ ...field, value: '日'.repeat(36) }],
      [{ ...field, scene: '\u0085' }]]) {
      assert.throws(() => validateArchive({ ...doc, persona }, memory, true), /unapproved_context_category/)
    }
  }
  assert.throws(() => validateArchive({ ...doc, persona: [field], memory: [] }, false, true))
  assert.throws(() => validateArchive({ ...doc, social: {}, persona: [field] }, true, true))
  assert.throws(() => validateArchive({ ...doc, identity: { ...doc.identity, id: 'local' } }, false, true))
})
