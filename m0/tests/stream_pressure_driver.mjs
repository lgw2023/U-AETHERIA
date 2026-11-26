// Drive the installed bridge callbacks against a real inherited socketpair.
import { createInterface } from 'node:readline'
import { apply } from '../../aetheria_m0/dsh_bridge.mjs'

const listeners = new Map()
const session = { id: process.env.AETHERIA_SPIKE_SESSION }
const agent = { session, status: 'running' }
apply({
  agents: { get: () => agent },
  on: (name, fn) => listeners.set(name, fn),
  effect() {}, tools: { register() {} }, systemPrompt: { context() {} },
})
const event = (type, data) => listeners.get('session/event')(session, { type, data })
const stream = frame => listeners.get('agent/assistant-stream')({ agent, frame })
event('turn/start', { turn: 1 })
event('user/message', { source: { kind: 'user' }, id: 'message' })
for await (const line of createInterface({ input: process.stdin })) {
  const { attemptId, pieces } = JSON.parse(line)
  if (!pieces) stream({ type: 'start', turn: 1, revision: 1, attemptId })
  else pieces.forEach((text, index) => stream({ type: 'chunk', attemptId, index,
    revision: index + 2, chunk: { type: 'text-delta', text } }))
  process.stdout.write('done\n')
}
