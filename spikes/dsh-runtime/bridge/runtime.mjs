// Spike-only Cordis plugin for the pinned DSH npm runtime.
import { appendFileSync, closeSync, fsyncSync, openSync } from 'node:fs'
import { Socket } from 'node:net'
import { createInterface } from 'node:readline'
import { setImmediate, setTimeout } from 'node:timers/promises'

export const name = 'aetheria-spike-bridge'
export const inject = ['agents', 'tools', 'sessionPersistence']

const VERSION = 1
const TOOL = 'spike_effect'
const RESULT = 'synthetic effect applied'
const ID = /^[a-zA-Z0-9_-]{1,64}$/
const FAULTS = new Set(['before_effect', 'after_effect', 'after_receipt'])
const isID = value => typeof value === 'string' && ID.test(value)

function hasReceipt(events, { messageId, turn, callId }) {
  const user = events.find(event => event.type === 'user/message'
    && event.data.id === messageId && event.data.source?.kind === 'user')
  if (!user) return
  const start = events.findLast(event => event.seq < user.seq && event.type === 'turn/start')
  if (start?.data.turn !== turn) return
  const call = events.find(event => event.seq > user.seq && event.type === 'tool/call'
    && event.data.turn === turn && event.data.callId === callId && event.data.name === TOOL)
  if (!call) return
  return events.find(event => event.seq > call.seq && event.type === 'tool/result'
    && event.data.turn === turn && event.data.message?.toolCallId === callId
    && event.data.message.source?.kind === 'tool' && event.data.message.source.callId === callId
    && !event.data.error && event.data.message.isError !== true
    && event.data.message.content.some(block => block.type === 'text' && block.text === RESULT))
}

export function apply(ctx) {
  const fd = Number(process.env.AETHERIA_SPIKE_FD)
  const sessionId = process.env.AETHERIA_SPIKE_SESSION
  const effectPath = process.env.AETHERIA_SPIKE_EFFECTS
  if (!Number.isInteger(fd) || fd < 3 || !isID(sessionId) || !effectPath) {
    throw new Error('Spike bridge requires a private channel and isolated paths')
  }
  const socket = new Socket({ fd, readable: true, writable: true })
  const input = createInterface({ input: socket, crlfDelay: Infinity })
  const send = frame => {
    if (!socket.destroyed) socket.write(JSON.stringify(frame) + '\n')
  }
  socket.on('error', () => socket.destroy())
  ctx.effect(() => () => { input.close(); socket.destroy() })

  let active
  let fault
  const calls = new Map()
  const identity = turn => ({ sessionId, messageId: turn.messageId, turn: turn.turn })
  async function receipt(fields) {
    try {
      if (!await ctx.sessionPersistence.stat(sessionId)) return { state: 'unknown' }
      const reader = await ctx.sessionPersistence.open(sessionId, 'read')
      try {
        const { events } = await reader.read()
        const event = hasReceipt(events, fields)
        return event ? { state: 'succeeded', eventSeq: event.seq, source: 'dsh-session-log' }
          : { state: 'unknown' }
      } finally {
        await reader.close()
      }
    } catch {
      return { state: 'unknown' }
    }
  }

  input.on('line', async line => {
    let request
    try {
      request = JSON.parse(line)
      const { id, method } = request
      if (!Number.isSafeInteger(id)) return
      let result
      switch (method) {
        case 'configureFault':
          if (active || fault || !FAULTS.has(request.point) || !isID(request.callId)) throw Error()
          fault = { point: request.point, callId: request.callId }
          result = { configured: true }
          break
        case 'cancelTurn': {
          const agent = ctx.agents.get(sessionId)
          const exact = active?.messageId && agent === active.agent && agent?.status === 'running'
            && request.sessionId === sessionId && request.messageId === active.messageId
            && request.turn === active.turn && request.attemptId === (active.attemptId ?? null)
            && !active.cancelling
          if (exact) {
            active.cancelling = true
            agent.cancel({ kind: 'user' }, { keepInbox: true })
          }
          result = { accepted: Boolean(exact) }
          break
        }
        case 'toolReceipt':
          if (request.sessionId !== sessionId || !isID(request.messageId)
            || !isID(request.callId) || !Number.isSafeInteger(request.turn)) throw Error()
          try {
            await ctx.sessionPersistence.flush()
            result = await receipt(request)
          } catch {
            result = { state: 'unknown' }
          }
          break
        default:
          throw Error()
      }
      send({ id, result })
    } catch {
      if (Number.isSafeInteger(request?.id)) send({ id: request.id, error: 'bridge_request_rejected' })
    }
  })

  ctx.on('session/event', (session, event) => {
    if (String(session.id) !== sessionId) return
    const data = event.data
    switch (event.type) {
      case 'turn/start':
        active = { turn: data.turn, agent: ctx.agents.get(sessionId), messages: [] }
        break
      case 'user/message':
        if (active && data.source?.kind === 'user') {
          if (active.messageId) {
            // The Spike admits one ordinary prompt per turn.
            active = undefined
            send({ event: 'mapping_error' })
            break
          }
          active.messageId = data.id
          send({ event: 'turn', ...identity(active) })
        }
        break
      case 'tool/call':
        if (active?.messageId && data.turn === active.turn && data.name === TOOL) {
          const call = { ...identity(active), callId: data.callId }
          calls.set(data.callId, call)
          send({ event: 'tool_call', ...call })
        }
        break
      case 'tool/result': {
        const call = calls.get(data.message?.toolCallId)
        if (!call || call.turn !== data.turn) break
        calls.delete(call.callId)
        void (async () => {
          // All synchronous session/event listeners must see the append before we flush.
          await setImmediate()
          await ctx.sessionPersistence.flush()
          const proof = await receipt(call)
          if (fault?.point === 'after_receipt' && fault.callId === call.callId && proof.state === 'succeeded') {
            send({ event: 'checkpoint', point: 'after_receipt', ...call, eventSeq: proof.eventSeq })
            return
          }
          send({ event: 'receipt', ...call, ...proof })
        })().catch(() => send({ event: 'receipt', ...call, state: 'unknown' }))
        break
      }
      case 'assistant/message':
        if (active && active.turn === data.turn) {
          active.messages.push({
            messageId: data.message.id,
            text: data.message.content.filter(block => block.type === 'text').map(block => block.text).join(''),
          })
        }
        break
      case 'turn/end': {
        const turn = active
        active = undefined
        if (!turn?.messageId || data.turn !== turn.turn) break
        void (async () => {
          await setImmediate()
          await ctx.sessionPersistence.flush()
          send({ event: 'terminal', ...identity(turn), kind: data.reason.kind,
                 cause: data.reason.reason?.kind ?? null,
                 messages: data.reason.kind === 'completed' ? turn.messages : [] })
        })().catch(() => send({ event: 'persistence_error', ...identity(turn) }))
        break
      }
    }
  })

  ctx.on('agent/assistant-stream', ({ agent, frame }) => {
    if (!active?.messageId || agent !== active.agent) return
    if (frame.type === 'start') {
      if (frame.turn !== active.turn) return
      active.attemptId = frame.attemptId
      active.streamOpen = true
      send({ event: 'attempt', ...identity(active), attemptId: frame.attemptId, revision: frame.revision })
    } else if (active.streamOpen && frame.attemptId === active.attemptId && frame.type === 'chunk'
               && frame.chunk.type === 'text-delta') {
      send({ event: 'delta', ...identity(active), attemptId: frame.attemptId,
             revision: frame.revision, index: frame.index, text: frame.chunk.text,
             runtimeMs: frame.time, bridgeMs: Date.now() })
    } else if (frame.attemptId === active.attemptId && frame.type === 'end') {
      active.streamOpen = false
    }
  })

  ctx.tools.register({
    name: TOOL,
    description: 'Append one synthetic marker in an isolated D6 test workspace.',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: { schema: { type: 'string' }, render: (_args, value) => [{ type: 'text', text: value }] },
    async execute(args, exec) {
      const call = calls.get(exec.callId)
      if (!call || exec.agent.session.id !== sessionId || fault?.callId !== exec.callId
          || !args || typeof args !== 'object' || Object.keys(args).length !== 0) {
        throw Error('outside synthetic test scope')
      }
      if (fault.point === 'before_effect') {
        await ctx.sessionPersistence.flush()
        send({ event: 'checkpoint', point: fault.point, ...call })
        await setTimeout(60_000, undefined, { signal: exec.signal })
        throw Error('fault checkpoint expired before test termination')
      }
      exec.signal.throwIfAborted()
      const file = openSync(effectPath, 'a', 0o600)
      try {
        appendFileSync(file, exec.callId + '\n')
        fsyncSync(file)
      } finally {
        closeSync(file)
      }
      if (fault.point === 'after_effect') {
        send({ event: 'checkpoint', point: fault.point, ...call })
        await setTimeout(60_000, undefined, { signal: exec.signal })
        throw Error('fault checkpoint expired before test termination')
      }
      return RESULT
    },
  })
  send({ event: 'ready', version: VERSION })
}
