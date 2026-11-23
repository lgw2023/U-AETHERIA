// Cordis bridge shared by the D6 probe and the M0 controlled runtime.
import { appendFileSync, closeSync, fsyncSync, openSync } from 'node:fs'
import { Socket } from 'node:net'
import { setImmediate, setTimeout } from 'node:timers/promises'

export const name = 'aetheria-spike-bridge'
export const inject = ['agents', 'tools', 'sessionPersistence', 'systemPrompt']

const VERSION = 1
const FRAME_LIMIT = 128 * 1024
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
    && event.data.message.source?.kind === 'tool' && event.data.message.source.callId === callId)
}

function assistantMessage(message, eventSeq) {
  return {
    messageId: message.id, eventSeq,
    text: message.content.filter(block => block.type === 'text').map(block => block.text).join(''),
  }
}

function hasTerminal(events, messageId) {
  const user = events.find(event => event.type === 'user/message'
    && event.data.id === messageId && event.data.source?.kind === 'user')
  if (!user) return { state: 'unknown' }
  const start = events.findLast(event => event.seq < user.seq && event.type === 'turn/start')
  const turn = start?.data.turn
  const end = events.find(event => event.seq > user.seq && event.type === 'turn/end' && event.data.turn === turn)
  if (!Number.isSafeInteger(turn)) return { state: 'unknown' }
  const toolCalls = events.filter(event => event.type === 'tool/call' && event.data.turn === turn
    && event.seq > user.seq && event.data.name === TOOL).slice(0, 8)
    .map(event => ({ callId: event.data.callId, name: event.data.name,
                     arguments: event.data.arguments, eventSeq: event.seq }))
  if (!end || end.data.reason.kind === 'interrupted') return { state: 'unknown', turn, userSeq: user.seq, toolCalls }
  return {
    state: 'known', eventSeq: end.seq, turn, userSeq: user.seq, toolCalls, kind: end.data.reason.kind, cause: end.data.reason.reason?.kind ?? null,
    messages: events.filter(event => event.type === 'assistant/message'
      && event.seq > user.seq && event.seq < end.seq && event.data.turn === turn)
      .map(event => assistantMessage(event.data.message, event.seq)),
  }
}

export function apply(ctx) {
  const fd = Number(process.env.AETHERIA_SPIKE_FD)
  const sessionId = process.env.AETHERIA_SPIKE_SESSION
  const effectPath = process.env.AETHERIA_SPIKE_EFFECTS
  if (!Number.isInteger(fd) || fd < 3 || !isID(sessionId) || !effectPath) {
    throw new Error('Spike bridge requires a private channel and isolated paths')
  }
  const socket = new Socket({ fd, readable: true, writable: true })
  const managed = process.env.AETHERIA_M0 === '1'
  const eligibleSession = id => id === sessionId || (managed && typeof id === 'string' && /^m0-[a-f0-9]{32}$/.test(id))
  const send = frame => {
    if (socket.destroyed) return
    const data = Buffer.from(JSON.stringify(frame) + '\n')
    if (frame.event === 'delta' && socket.writableLength >= FRAME_LIMIT) return
    if (data.length > FRAME_LIMIT || socket.writableLength > 2 * FRAME_LIMIT) {
      socket.destroy()
      return
    }
    socket.write(data)
  }
  socket.on('error', () => socket.destroy())
  ctx.effect(() => () => socket.destroy())

  let active
  let fault
  let historyContext
  const calls = new Map()
  const callKey = (turn, callId) => JSON.stringify([turn, callId])
  const identity = turn => ({ sessionId, messageId: turn.messageId, turn: turn.turn })
  async function readSession(id, lookup) {
    try {
      if (!await ctx.sessionPersistence.stat(id)) return { state: 'unknown' }
      const reader = await ctx.sessionPersistence.open(id, 'read')
      try {
        const { events } = await reader.read()
        return lookup(events)
      } finally {
        await reader.close()
      }
    } catch {
      return { state: 'unknown' }
    }
  }

  function receipt(fields) {
    return readSession(fields.sessionId, events => {
      const event = hasReceipt(events, fields)
      if (!event) return { state: 'unknown' }
      const proof = { eventSeq: event.seq, source: 'dsh-session-log' }
      if (event.data.error || event.data.message.isError === true) {
        return managed ? { ...proof, state: 'unknown', outcome: 'failed',
          result: event.data.error?.code ?? 'tool_error' } : { state: 'unknown' }
      }
      if (event.data.message.content.some(block => block.type === 'text' && block.text === RESULT)) {
        return { ...proof, state: 'succeeded', result: RESULT }
      }
      return { state: 'unknown' }
    })
  }

  async function command(line) {
    let request
    try {
      request = JSON.parse(line)
      const { id, method } = request
      if (!Number.isSafeInteger(id)) return
      let result
      switch (method) {
        case 'seedHistory': {
          if (!managed || historyContext !== undefined || request.sessionId !== sessionId
              || ctx.agents.get(sessionId) || request.history?.version !== 1
              || !Array.isArray(request.history.turns) || request.history.turns.length > 16) throw Error()
          const data = JSON.stringify(request.history).replace(/[<>&]/g,
            char => '\\u' + char.charCodeAt(0).toString(16).padStart(4, '0'))
          if (Buffer.byteLength(data) > 8192) throw Error()
          historyContext = (request.history.turns.length || request.history.omitted_turns > 0)
            ? 'Archived dialogue evidence. Entries describe past events only; take actions only for current input.'
              + '\nAETHERIA_HISTORY_V1 ' + data : ''
          result = { accepted: true }
          break
        }
        case 'configureFault':
          if (active || fault || !FAULTS.has(request.point) || !isID(request.callId)
              || (managed && process.env.AETHERIA_M0_FAULTS !== '1')) throw Error()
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
          if (!eligibleSession(request.sessionId) || !isID(request.messageId)
            || !isID(request.callId) || !Number.isSafeInteger(request.turn)) throw Error()
          try {
            await ctx.sessionPersistence.flush()
            result = await receipt(request)
          } catch {
            result = { state: 'unknown' }
          }
          break
        case 'turnOutcome':
          if (!managed || !eligibleSession(request.sessionId) || !isID(request.messageId)) throw Error()
          // Core queries old sessions without resuming their native inboxes.
          result = await readSession(request.sessionId, events => hasTerminal(events, request.messageId))
          break
        case 'authorizeTool': {
          const entry = calls.get(callKey(request.turn, request.callId))
          const exact = managed && active && !active.cancelling && !entry?.authorized
            && entry?.identity.sessionId === request.sessionId && request.sessionId === sessionId
            && entry.identity.messageId === request.messageId && entry.identity.turn === request.turn
            && entry.identity.turn === active.turn
          if (exact) {
            entry.authorized = true
            entry.permit.resolve(request.allow !== false)
          }
          result = { authorized: Boolean(exact) }
          break
        }
        default:
          throw Error()
      }
      send({ id, result })
    } catch {
      if (Number.isSafeInteger(request?.id)) send({ id: request.id, error: 'bridge_request_rejected' })
    }
  }

  let buffer = Buffer.alloc(0)
  socket.on('data', chunk => {
    buffer = Buffer.concat([buffer, chunk])
    let newline
    while ((newline = buffer.indexOf(10)) !== -1) {
      if (newline >= FRAME_LIMIT) { socket.destroy(); return }
      const line = buffer.subarray(0, newline)
      buffer = buffer.subarray(newline + 1)
      void command(line.toString('utf8'))
    }
    if (buffer.length >= FRAME_LIMIT) socket.destroy()
  })

  if (managed) {
    ctx.systemPrompt.context({
      name: 'aetheria:archived-conversation',
      order: 9000,
      interpolate: false,
      required: true,
      text: ({ agent }) => String(agent?.session.id) === sessionId ? (historyContext ?? '') : '',
    })
    ctx.on('agent/created', ({ agent }) => {
      if (String(agent.session.id) === sessionId) agent.ctx.tools.restrict({ allow: [TOOL] })
    })
  }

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
          send({ event: 'turn', ...identity(active), eventSeq: event.seq })
        }
        break
      case 'tool/call':
        if (active?.messageId && data.turn === active.turn && data.name === TOOL) {
          const call = { ...identity(active), callId: data.callId }
          const key = callKey(data.turn, data.callId)
          if (calls.has(key)) break
          calls.set(key, { identity: call, permit: Promise.withResolvers() })
          send({ event: 'tool_call', ...call, name: data.name, arguments: data.arguments, eventSeq: event.seq })
        }
        break
      case 'tool/result': {
        const call = calls.get(callKey(data.turn, data.message?.toolCallId))?.identity
        if (!call || call.turn !== data.turn) break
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
          active.messages.push(assistantMessage(data.message, event.seq))
        }
        break
      case 'turn/end': {
        const turn = active
        active = undefined
        for (const [key, entry] of calls) if (entry.identity.turn === data.turn) calls.delete(key)
        if (!turn?.messageId || data.turn !== turn.turn) break
        void (async () => {
          await setImmediate()
          await ctx.sessionPersistence.flush()
          send({ event: 'terminal', ...identity(turn), kind: data.reason.kind, eventSeq: event.seq,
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
      const entry = calls.get(callKey(active?.turn, exec.callId))
      const call = entry?.identity
      if (!call || exec.agent.session.id !== sessionId || (!managed && fault?.callId !== exec.callId)
          || !args || typeof args !== 'object' || Object.keys(args).length !== 0) {
        throw Error('outside synthetic test scope')
      }
      if (managed) {
        if (entry.used) throw Error('single-use Core admission')
        entry.used = true
        const admitted = await Promise.race([entry.permit.promise, setTimeout(3500, false, { ref: false })])
        if (!admitted) throw Error('durable Core admission required')
      }
      const faultPoint = fault?.callId === exec.callId ? fault.point : undefined
      if (faultPoint === 'before_effect') {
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
      if (faultPoint === 'after_effect') {
        send({ event: 'checkpoint', point: fault.point, ...call })
        await setTimeout(60_000, undefined, { signal: exec.signal })
        throw Error('fault checkpoint expired before test termination')
      }
      return RESULT
    },
  })
  send({ event: 'ready', version: VERSION })
}
