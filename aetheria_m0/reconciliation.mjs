// Only fixed public reason codes cross the private channel; provider messages may contain input.
export function terminalCause(reason) {
  if (reason.kind !== 'error') return reason.reason?.kind ?? null
  const error = reason.error ?? {}
  if (['model_not_found', 'model_unavailable', 'Model Not Exist'].includes(error.message)) return 'model_unavailable'
  const codes = { AUTH: 'authentication', RATE_LIMIT: 'rate_limit', MODEL_UNSUPPORTED: 'model_unavailable',
    UNKNOWN_MODEL: 'model_unavailable', TIMEOUT: 'timeout', STREAM_CLOSED: 'disconnected',
    TRANSPORT: 'connection_failed', QUOTA: 'quota', SERVER: 'server_error' }
  return codes[error.code] ?? 'unknown_service_error'
}

// Cold-only indexing and shared evidence shapes for the pinned DSH bridge.
export const TOOL = 'spike_effect'
export const RESULT = 'synthetic effect applied'

export function hasReceipt(events, { messageId, turn, callId }) {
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

export function assistantMessage(message, eventSeq, occurredAt) {
  return {
    messageId: message.id, eventSeq, ...(Number.isSafeInteger(occurredAt) ? { occurredAt } : {}),
    text: message.content.filter(block => block.type === 'text').map(block => block.text).join(''),
  }
}

// Kept as the M0.1 baseline for the independent cold-read benchmark.
export function hasTerminal(events, messageId) {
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
    state: 'known', eventSeq: end.seq, turn, userSeq: user.seq, toolCalls, kind: end.data.reason.kind, cause: terminalCause(end.data.reason),
    messages: events.filter(event => event.type === 'assistant/message'
      && event.seq > user.seq && event.seq < end.seq && event.data.turn === turn)
      .map(event => assistantMessage(event.data.message, event.seq)),
  }
}

export async function readHistory(storage, sessionId, { checkPresence = false } = {}) {
  try {
    if (checkPresence && !await storage.stat(sessionId)) return undefined
    const handle = await storage.open(sessionId, 'read')
    try {
      return (await handle.read()).events
    } finally {
      await handle.close()
    }
  } catch {
    // The caller has no trustworthy evidence for a missing or unreadable log.
    return undefined
  }
}

export function receiptProof(event, managed = true) {
  if (!event) return { state: 'unknown' }
  const proof = { eventSeq: event.seq, source: 'dsh-session-log',
    ...(event.time > 0 && Number.isSafeInteger(event.time) ? { occurredAt: event.time } : {}) }
  if (event.data.error || event.data.message.isError === true) {
    return managed ? { ...proof, state: 'unknown', outcome: 'failed',
      result: event.data.error?.code ?? 'tool_error' } : { state: 'unknown' }
  }
  if (event.data.message.content.some(block => block.type === 'text' && block.text === RESULT)) {
    return { ...proof, state: 'succeeded', result: RESULT }
  }
  return { state: 'unknown' }
}

const REPAIR_CODES = new Set(['TOOL_NOT_STARTED', 'TOOL_OUTCOME_UNKNOWN'])

export function indexHistory(events) {
  const messages = new Map()
  let active
  for (const event of events) {
    const data = event.data
    if (event.type === 'turn/start') {
      active = { number: data.turn, calls: new Map(), messages: [] }
      continue
    }
    if (!active) continue
    if (event.type === 'user/message' && data.source?.kind === 'user') {
      if (active.user || messages.has(data.id)) {
        if (active.user) messages.set(active.user.data.id, null)
        active.ambiguous = true
      }
      active.user = event
      messages.set(data.id, active.ambiguous ? null : active)
      continue
    }
    if (!active.user || active.ambiguous || data?.turn !== active.number) continue
    switch (event.type) {
      case 'tool/call':
        if (data.name === TOOL && !active.calls.has(data.callId) && active.calls.size < 8) {
          active.calls.set(data.callId, { event })
        }
        break
      case 'tool/result': {
        const message = data.message
        const call = active.calls.get(message?.toolCallId)
        if (call && !call.receipt && message.source?.kind === 'tool'
            && message.source.callId === message.toolCallId && !REPAIR_CODES.has(data.error?.code)) {
          call.receipt = event
        }
        break
      }
      case 'assistant/message':
        active.messages.push(event)
        break
      case 'turn/end':
        if (data.reason.kind !== 'interrupted') active.terminal = event
        active = undefined
        break
    }
  }
  return messages
}

export function lookup(index, target) {
  const { messageId, turn, terminal } = target
  const entry = index.get(messageId)
  if (!entry || (turn !== null && turn !== entry.number)) return { messageId, state: 'unknown' }
  const toolCalls = [...entry.calls].map(([callId, call]) => ({
    callId, name: call.event.data.name, arguments: call.event.data.arguments, eventSeq: call.event.seq,
    receipt: receiptProof(call.receipt),
  }))
  const base = { messageId, turn: entry.number, userSeq: entry.user.seq, toolCalls }
  if (!terminal || !entry.terminal) return { ...base, state: 'unknown' }
  const end = entry.terminal
  return {
    ...base, state: 'known', kind: end.data.reason.kind, cause: terminalCause(end.data.reason),
    eventSeq: end.seq,
    messages: end.data.reason.kind === 'completed'
      ? entry.messages.map(event => assistantMessage(event.data.message, event.seq, event.time)) : [],
  }
}
