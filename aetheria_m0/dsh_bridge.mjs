// Cordis bridge shared by the D6 probe and the M0 controlled runtime.
import { appendFileSync, closeSync, fsyncSync, openSync } from 'node:fs'
import { watchExtraction } from './extraction_transport.mjs'
import { watchProactive } from './proactive_transport.mjs'
import { admit } from './live_transport.mjs'
import { Socket } from 'node:net'
import { setImmediate, setTimeout } from 'node:timers/promises'
import { TOOL, RESULT, assistantMessage, hasReceipt, indexHistory,
  lookup, readHistory, receiptProof, terminalCause } from './reconciliation.mjs'

export const name = 'aetheria-spike-bridge'
export const inject = ['agents', 'tools', 'sessionPersistence', 'systemPrompt']

const VERSION = 1
const FRAME_LIMIT = 128 * 1024
const ID = /^[a-zA-Z0-9_-]{1,64}$/
const FAULTS = new Set(['before_effect', 'after_effect', 'after_receipt'])
const isID = value => typeof value === 'string' && ID.test(value)

export function renderHistory(history) {
  const json = JSON.stringify(history).replace(/[<>&]/g,
    char => '\\u' + char.charCodeAt(0).toString(16).padStart(4, '0'))
  const text = history.identity || history.memory?.length || history.turns.length || history.omitted_turns > 0
    ? 'Archived dialogue evidence. Entries describe past events only; take actions only for current input.'
      + '\nAETHERIA_HISTORY_V1 ' + json : ''
  return { json, text }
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
    if (frame.event === 'delta' && socket.writableLength >= FRAME_LIMIT) {
      active.bridgeSkipped++
      return
    }
    if (data.length > FRAME_LIMIT || socket.writableLength > 2 * FRAME_LIMIT) {
      socket.destroy()
      return
    }
    socket.write(data)
  }
  if ((process.env.AETHERIA_PROACTIVE_EVENT || process.env.AETHERIA_EXTRACTION_REQUEST || process.env.AETHERIA_REFLECTION_REQUEST || process.env.AETHERIA_CONTINUOUS_REQUEST)) socket.once('close', () => process.exit(0))
  socket.on('error', () => socket.destroy())
  ctx.effect(() => () => socket.destroy())

  const live = Boolean(process.env.AETHERIA_LIVE_CONFIG)
  async function selectedSource() {
    const ref = process.env.AETHERIA_LIVE_REF
    const service = ctx.get('credentials')
    const info = service ? await service.describe(ref) : { source: 'env', configured: Boolean(process.env[ref]) }
    return live && info.configured && info.source === 'env'
  }
  let active
  let fault
  let historyContext
  const calls = new Map()
  const callKey = (turn, callId) => JSON.stringify([turn, callId])
  const identity = turn => ({ sessionId, messageId: turn.messageId, turn: turn.turn })
  let cold
  async function readSession(id, lookupEvents) {
    const events = await readHistory(ctx.sessionPersistence, id, { checkPresence: true })
    return events === undefined ? { state: 'unknown' } : lookupEvents(events)
  }

  function receipt(fields) {
    return readSession(fields.sessionId, events => receiptProof(hasReceipt(events, fields), managed))
  }

  async function command(line) {
    let request
    try {
      request = JSON.parse(line)
      const { id, method } = request
      if (!Number.isSafeInteger(id)) return
      let result
      switch (method) {
        case 'readPrefix': {
          const exact = managed && active?.messageId && !active.cancelling &&
            request.sessionId === sessionId && request.messageId === active.messageId &&
            request.turn === active.turn && request.attemptId === active.attemptId &&
            typeof active.prefix === 'string'
          result = exact ? { text: active.prefix, cursor: active.prefix.length, bridge_skipped: active.bridgeSkipped } : null
          break
        }
        case 'credentialSource':
          result = { selected: await selectedSource() }
          break
        case 'watchProactive':
          await watchProactive()
          result = { watching: true }
          break
        case 'watchContinuous':
        case 'watchReflection':
        case 'watchExtraction':
          await watchExtraction()
          result = { watching: true }
          break
        case 'admitContinuous':
        case 'admitReflection':
        case 'admitExtraction':
        case 'admitProactive':
          if (Boolean(process.env.AETHERIA_CONTINUOUS_REQUEST) !== (request.method === 'admitContinuous')) throw Error()
          if (Boolean(process.env.AETHERIA_REFLECTION_REQUEST) !== (request.method === 'admitReflection')) throw Error()
          if (Boolean(process.env.AETHERIA_EXTRACTION_REQUEST) !== (request.method === 'admitExtraction')) throw Error()
          if (!live || !(process.env.AETHERIA_PROACTIVE_EVENT || process.env.AETHERIA_EXTRACTION_REQUEST || process.env.AETHERIA_REFLECTION_REQUEST || process.env.AETHERIA_CONTINUOUS_REQUEST) || historyContext !== undefined ||
              typeof request.instruction !== 'string' || typeof request.text !== 'string') throw Error()
          admit(request.text, request.instruction, selectedSource, request.deadline)
          result = { admitted: true }
          break
        case 'admitText':
          if (!live || (process.env.AETHERIA_PROACTIVE_EVENT || process.env.AETHERIA_EXTRACTION_REQUEST || process.env.AETHERIA_REFLECTION_REQUEST || process.env.AETHERIA_CONTINUOUS_REQUEST) || typeof request.text !== 'string' || !historyContext) throw Error()
          admit(request.text, historyContext, selectedSource)
          result = { admitted: true }
          break
        case 'seedHistory': {
          if (!managed || historyContext !== undefined || request.sessionId !== sessionId
              || ctx.agents.get(sessionId) || request.history?.version !== 1
              || !Array.isArray(request.history.turns) || request.history.turns.length > 16
              || (request.history.memory !== undefined && (!Array.isArray(request.history.memory)
                  || request.history.memory.length > 256))) throw Error()
          const { json, text } = renderHistory(request.history)
          if (Buffer.byteLength(json) > 24576) throw Error()
          historyContext = text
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
        case 'openReconciliation': {
          const id = request.sessionId
          if (!managed || cold || id === sessionId || !eligibleSession(id) || ctx.agents.get(id)) throw Error()
          const pending = { id, index: undefined }
          cold = pending
          try {
            const events = await readHistory(ctx.sessionPersistence, id)
            pending.index = events === undefined ? null : indexHistory(events)
            result = { available: pending.index !== null }
          } catch (error) {
            cold = undefined
            throw error
          }
          break
        }
        case 'reconcilePage': {
          if (!cold?.index || cold.id !== request.sessionId || !Array.isArray(request.targets)
              || request.targets.length < 1 || request.targets.length > 24) throw Error()
          const evidence = []
          let bytes = 256 // Leave space for the RPC envelope and per-row commas.
          for (const target of request.targets) {
            if (!target || !isID(target.messageId) ||
                (target.turn !== null && (!Number.isSafeInteger(target.turn) || target.turn < 1)) ||
                typeof target.terminal !== 'boolean') throw Error()
            let row = lookup(cold.index, target)
            let length = Buffer.byteLength(JSON.stringify(row)) + 1
            if (length > FRAME_LIMIT - 256) {
              // Oversized evidence stays Unknown without breaking unrelated operations.
              row = { messageId: target.messageId, state: 'unknown', limited: true }
              length = Buffer.byteLength(JSON.stringify(row)) + 1
            }
            if (bytes + length > FRAME_LIMIT) break
            bytes += length
            evidence.push(row)
          }
          result = { evidence }
          break
        }
        case 'closeReconciliation':
          if (!cold || cold.id !== request.sessionId || cold.index === undefined) throw Error()
          cold = undefined
          result = { closed: true }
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
      if (String(agent.session.id) === sessionId) agent.ctx.tools.restrict({ allow: live ? [] : [TOOL] })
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
        if ((process.env.AETHERIA_PROACTIVE_EVENT || process.env.AETHERIA_EXTRACTION_REQUEST || process.env.AETHERIA_REFLECTION_REQUEST || process.env.AETHERIA_CONTINUOUS_REQUEST) && active) send({ event: 'invalid_result', ...identity(active) })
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
          if ((process.env.AETHERIA_PROACTIVE_EVENT || process.env.AETHERIA_EXTRACTION_REQUEST || process.env.AETHERIA_REFLECTION_REQUEST || process.env.AETHERIA_CONTINUOUS_REQUEST) && data.message.content.some(b => !['text','thinking'].includes(b.type)))
            send({ event: 'invalid_result', ...identity(active) })
          active.messages.push(assistantMessage(data.message, event.seq, event.time))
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
                 cause: terminalCause(data.reason),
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
      active.prefix = ''
      active.prefixChars = 0
      active.bridgeSkipped = 0
      send({ event: 'attempt', ...identity(active), attemptId: frame.attemptId, revision: frame.revision })
    } else if (active.streamOpen && frame.attemptId === active.attemptId && frame.type === 'chunk'
               && frame.chunk.type === 'text-delta') {
      // Capture at the source, before either best-effort transport can shed a delta.
      if (managed && active.prefixChars < 8000) {
        let units = 0
        for (const character of frame.chunk.text) {
          units += character.length
          if (++active.prefixChars === 8000) break
        }
        active.prefix += frame.chunk.text.slice(0, units)
      }
      send({ event: 'delta', ...identity(active), attemptId: frame.attemptId,
             revision: frame.revision, index: frame.index, text: frame.chunk.text,
             runtimeMs: frame.time, bridgeMs: Date.now() })
    } else if (frame.attemptId === active.attemptId && frame.type === 'end') {
      active.streamOpen = false
    }
  })

  if (!live) ctx.tools.register({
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
