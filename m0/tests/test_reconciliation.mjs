import assert from 'node:assert/strict'
import test from 'node:test'
import { indexHistory, lookup, readHistory, RESULT, TOOL } from '../../aetheria_m0/reconciliation.mjs'

function fixture() {
  const events = []
  function add(type, data) {
    events.push({ type, data, seq: events.length })
  }
  function open(turn, id) {
    add('turn/start', { turn })
    add('user/message', { id, source: { kind: 'user' } })
  }
  function call(turn, callId) {
    add('tool/call', { turn, callId, name: TOOL, arguments: '{}' })
  }
  function receipt(turn, callId, { failure, sourceId = callId } = {}) {
    add('tool/result', { turn, message: { toolCallId: callId, source: { kind: 'tool', callId: sourceId },
      content: [{ type: 'text', text: RESULT }], isError: Boolean(failure) },
    ...failure && { error: { code: failure } } })
  }
  open(1, 'first')
  call(1, 'same')
  receipt(1, 'same')
  add('assistant/message', { turn: 1, message: { id: 'answer', content: [{ type: 'text', text: 'ok' }] } })
  add('turn/end', { turn: 1, reason: { kind: 'completed' } })
  open(2, 'second')
  call(2, 'same')
  call(2, 'pending')
  call(2, 'bad-source')
  receipt(2, 'same', { failure: 'REAL_FAILURE' })
  receipt(2, 'pending', { failure: 'TOOL_OUTCOME_UNKNOWN' })
  receipt(2, 'bad-source', { sourceId: 'same' })
  add('turn/end', { turn: 2, reason: { kind: 'interrupted' } })
  return { events, open, add }
}

test('reads once through read-only handle and closes, including read failure', async () => {
  const { events } = fixture()
  for (const failed of [false, true]) {
    const calls = []
    const store = {
      async open(id, access) {
        calls.push([id, access])
        return {
          async read() {
            calls.push('read')
            if (failed) throw Error()
            return { events }
          },
          async close() { calls.push('close') },
        }
      },
    }
    const result = await readHistory(store, 'native')
    assert.deepEqual(result, failed ? undefined : events)
    assert.deepEqual(calls, [['native', 'read'], 'read', 'close'])
    if (result) {
      const index = indexHistory(result)
      assert.equal(lookup(index, { messageId: 'first', turn: 1, terminal: true }).state, 'known')
      assert.equal(lookup(index, { messageId: 'second', turn: 2, terminal: true }).state, 'unknown')
      assert.equal(calls.length, 3)
    }
  }
})

test('separates tools by turn and preserves independent evidence', () => {
  const index = indexHistory(fixture().events)
  const row = lookup(index, { messageId: 'first', turn: 1, terminal: true })
  assert.equal(row.state, 'known')
  assert.equal(row.kind, 'completed')
  assert.deepEqual(row.messages.map(message => message.messageId), ['answer'])
  assert.equal(row.toolCalls[0].receipt.state, 'succeeded')
  const second = lookup(index, { messageId: 'second', turn: null, terminal: true })
  assert.equal(second.state, 'unknown')
  assert.deepEqual(second.toolCalls.map(call => call.receipt.state), ['unknown', 'unknown', 'unknown'])
  assert.deepEqual(second.toolCalls.map(call => call.receipt.outcome), ['failed', undefined, undefined])
  assert.deepEqual(lookup(index, { messageId: 'second', turn: 1, terminal: true }),
    { messageId: 'second', state: 'unknown' })
  assert.equal(lookup(index, { messageId: 'first', turn: 1, terminal: false }).messages, undefined)
})

test('ambiguous ordinary input does not match an operation', () => {
  const { events, open, add } = fixture()
  open(3, 'first')
  add('user/message', { id: 'other', source: { kind: 'user' } })
  const index = indexHistory(events)
  for (const messageId of ['first', 'other']) {
    assert.deepEqual(lookup(index, { messageId, turn: null, terminal: true }),
      { messageId, state: 'unknown' })
  }
})
