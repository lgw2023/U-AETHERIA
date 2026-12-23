// Ordinary text worker. The only way to send is the Core's single-use handoff.
import { createInterface } from 'node:readline'
import { Socket } from 'node:net'
import { randomUUID } from 'node:crypto'
import { readFileSync, statSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { admit, installTextHandoff, networkRejection, rotateText } from './live_transport.mjs'
import { renderHistory } from './dsh_bridge.mjs'
import { terminalCause } from './reconciliation.mjs'
import { publicPackage } from './dsh_packages.mjs'

const env = process.env
const cli = process.argv[2]
const bridge = new Socket({ fd: Number(env.AETHERIA_SPIKE_FD), readable: true, writable: true })
const model = env.AETHERIA_LIVE_MODEL
if (model !== 'deepseek-flash') throw Error('route_mismatch')
const maxTokens = Number(env.AETHERIA_LIVE_TOKENS)
const { DeepSeekAdapter, resolveAdapterOptions } = await publicPackage(cli, '@deepseek-ai/dsh-llm-deepseek')
const options = resolveAdapterOptions({
  baseURL: env.DEEPSEEK_BASE_URL, models: [{ id: model }], maxTokens, streamIdleTimeoutMs: 30_000,
})
const provider = new DeepSeekAdapter({
  options: () => options,
  resolveAuth: async () => ({ headers: { 'x-api-key': env[env.AETHERIA_LIVE_REF] } }),
  resolveUserId: () => 'aetheria',
  prepareExtensions: async () => ({ fields: {}, accept: async () => {} }),
})

let session = env.AETHERIA_SPIKE_SESSION
let history
let active
const uid = () => randomUUID().replaceAll('-', '')
const identity = ({ sessionId, messageId, turn, attemptId }) => ({ sessionId, messageId, turn, attemptId })
const matches = (turn, frame) => Object.entries(identity(turn)).every(([key, value]) => frame[key] === value)

async function selectedSource() {
  if (!env[env.AETHERIA_LIVE_REF]?.trim()) return false
  const path = join(env.DSH_HOME, '.credentials.yaml')
  try {
    const info = statSync(path)
    if (!info.isFile() || (info.mode & 0o077)) return false
    const { parseCredentialsDocument } = await publicPackage(cli, '@deepseek-ai/dsh-credentials-local')
    return !parseCredentialsDocument(readFileSync(path, 'utf8'), path).refs.has(env.AETHERIA_LIVE_REF)
  } catch (error) {
    return error.code === 'ENOENT'
  }
}

function output(frame) {
  if (bridge.destroyed) return
  const bytes = Buffer.from(JSON.stringify(frame) + '\n')
  if (bytes.length > 128 * 1024 || bridge.writableLength > 256 * 1024) {
    bridge.destroy()
    return
  }
  bridge.write(bytes)
}

installTextHandoff((send, witness, url, signal) => new Promise((resolve, reject) => {
  const turn = active
  if (!turn || turn.prepared || turn.authority) {
    witness.close()
    reject(Error('duplicate_prepare'))
    return
  }
  turn.witness = witness
  const request = witness.files['request.json']
  const nonce = uid()
  turn.prepared = { send, resolve, reject, signal, request, url, nonce }
  output({ event: 'prepared', ...identity(turn), request, url, nonce })
}))

function handoff(frame) {
  const turn = active
  const ready = turn?.prepared
  const auth = frame.authority
  if (!ready || turn.authority || !auth || auth.nonce !== ready.nonce || !matches(turn, auth) ||
      auth.request.sha256 !== ready.request.sha256 || auth.request.bytes !== ready.request.bytes ||
      auth.url !== ready.url || auth.route_revision !== env.AETHERIA_LIVE_REVISION ||
      auth.credential_generation !== (env.AETHERIA_KEYCHAIN_GENERATION ?? null) ||
      auth.epoch !== env.AETHERIA_TEXT_EPOCH) throw Error('stale_handoff')
  const now = Date.now()
  const elapsed = Number(process.hrtime.bigint() - BigInt(frame.issue_ns)) / 1e6
  turn.prepared = undefined
  if (ready.signal?.aborted || turn.abort.signal.aborted || elapsed < 0 ||
      now >= auth.expires_ms || elapsed >= frame.ttl_ms || Math.abs(now - (frame.issue_ms + elapsed)) > 50) {
    ready.reject(Error('expired_handoff'))
    return { accepted: false }
  }
  turn.authority = auth
  // Consume the permit and call the local transport in one synchronous segment.
  const response = ready.send()
  ready.resolve(response)
  return { accepted: true, nonce: auth.nonce }
}

async function run(turn, text) {
  let kind = 'completed', cause = null, finish, usage, transportFailure, bodyRejected
  const textBlocks = new Map()
  const observedTools = new Map()
  const ids = identity(turn)
  output({ event: 'turn', ...ids, eventSeq: 2 })
  try {
    const chunks = provider.stream({
      model, provider: 'deepseek-official', reasoningEffort: 'off', maxTokens,
      sessionId: turn.sessionId, signal: turn.abort.signal,
      messages: [{ role: 'user', content: [{ type: 'text', text }] }],
    })
    let index = 0
    for await (const part of chunks) {
      if (part.type === 'text-delta') {
        for (const char of part.text) {
          if (turn.prefixCount === 8000) break
          turn.prefix += char
          turn.prefixCount++
        }
        if (bridge.writableLength < 128 * 1024) {
          output({ event: 'delta', ...ids, revision: 1, index, text: part.text })
        } else {
          turn.skipped++
        }
        index++
      }
      if (part.type === 'block-end') {
        if (part.block.type === 'tool-call') observedTools.set(part.index, part.block)
        if (part.block.type === 'text') textBlocks.set(part.index, part.block.text)
      }
      if (part.type === 'usage') usage = part.usage
      if (part.type === 'finish') finish = part.reason.kind
    }
    let code
    if (finish === 'tool-calls') code = 'TRANSPORT'
    else if (finish === 'max-tokens') code = 'MAX_TOKENS'
    else if (finish !== 'stop' || ![...textBlocks.values()].some(Boolean)) code = 'EMPTY_RESPONSE'
    if (code) throw Object.assign(Error(code), { code })
  } catch (error) {
    kind = 'error'
    cause = terminalCause({ kind, error })
    if (turn.abort.signal.aborted) {
      kind = 'aborted'
      cause = 'user'
    } else if (turn.witness?.transportStarted && !turn.witness.headersReceived) {
      if (error.code === 'TIMEOUT') transportFailure = 'idle_timeout'
      if (error.code === 'TRANSPORT' && turn.witness.networkRejected) transportFailure = 'network_rejection'
    } else if (turn.witness?.response && error.code === 'TRANSPORT' && networkRejection(error.cause)) {
      bodyRejected = true
    }
  }
  const witness = turn.witness
  try {
    if (turn.authority && witness?.failed && witness.overflow && !turn.abort.signal.aborted) {
      // Keep the bridge alive until Core consumes this control event. No seal,
      // outcome, partial text or authority for another send.
      output({ event: 'overflow', ...ids, nonce: turn.authority.nonce, ...witness.overflow })
      return
    }
    if (!turn.authority || (!witness?.response && !transportFailure) || witness.failed) throw Error('unproven_terminal')
    const toolCalls = []
    if (finish === 'tool-calls') {
      for (const [, item] of [...observedTools].sort(([left], [right]) => left - right)) {
        if (item.name !== 'spike_effect' || !/^[A-Za-z0-9_-]{1,64}$/.test(item.id) ||
            toolCalls.some(call => call.callId === item.id) || toolCalls.length >= 8) continue
        const eventSeq = 3 + toolCalls.length * 2
        toolCalls.push({ callId: item.id, name: item.name, arguments: item.arguments, eventSeq,
          receipt: { state: 'unknown', outcome: 'failed', result: 'UNKNOWN_TOOL', source: 'text-worker-journal',
            eventSeq: eventSeq + 1, occurredAt: Date.now() } })
      }
    }
    const answer = [...textBlocks].sort(([left], [right]) => left - right).map(([, text]) => text).join('')
    const messages = kind === 'completed' ? [{ messageId: uid(), eventSeq: 3, occurredAt: Date.now(), text: answer }] : []
    const marker = join(dirname(env.AETHERIA_LIVE_WITNESS), 'proof-' + turn.sessionId + '.json')
    witness.seal(marker, {
      version: 1, executor: 'b-deepseek-adapter-0.2.2-rc.5', authority: turn.authority,
      response: witness.response ?? null, ...(transportFailure ? { transport_failure: transportFailure } : {}),
      ...(bodyRejected ? { body_rejected: true } : {}),
      outcome: { ...ids, state: 'known', userSeq: 2, toolCalls, usage: usage ?? null,
        eventSeq: 4 + toolCalls.length * 2, kind, cause, messages },
    })
    active = undefined
    // Transient metadata travels on the live bridge only, never in the seal.
    output({ event: 'proof', ...ids, turnExpression: kind === 'completed' ? witness.turnExpression : undefined })
  } catch {
    bridge.destroy()
  } finally {
    witness?.close()
  }
}

function command(frame) {
  switch (frame.method) {
    case 'ackOverflow':
      if (!active?.witness?.overflow || !matches(active, frame) ||
          active.authority.nonce !== frame.nonce || active.overflowAck) throw Error('bad_overflow_ack')
      active.overflowAck = true
      return { acknowledged: true }
    case 'handoff':
      return handoff(frame)
    case 'rotateText':
      if (active) throw Error('worker_busy')
      rotateText(frame.sessionId)
      session = frame.sessionId
      history = undefined
      return { rotated: true }
    case 'seedHistory': {
      if (history !== undefined || session !== frame.sessionId || frame.history?.version !== 1 ||
          !Array.isArray(frame.history.turns) || frame.history.turns.length > 16) throw Error('bad_history')
      const rendered = renderHistory(frame.history)
      if (Buffer.byteLength(rendered.json) > 24576) throw Error('bad_history')
      history = rendered.text
      return { accepted: true }
    }
    case 'submitText': {
      if (active || !history || frame.sessionId !== session || typeof frame.text !== 'string') throw Error('bad_prompt')
      admit(frame.text, history, selectedSource, undefined, frame.guidance)
      const turn = { sessionId: session, messageId: uid(), turn: 1, attemptId: uid(),
        prefix: '', prefixCount: 0, skipped: 0, abort: new AbortController() }
      active = turn
      setImmediate(run, turn, frame.text)
      return { messageId: turn.messageId }
    }
    case 'readPrefix':
      return active && matches(active, frame) && !active.abort.signal.aborted
        ? { text: active.prefix, cursor: active.prefix.length, bridge_skipped: active.skipped } : null
    default:
      throw Error('unknown_method')
  }
}

createInterface({ input: bridge }).on('line', line => {
  let frame
  try {
    frame = JSON.parse(line)
    output({ id: frame.id, result: command(frame) })
  } catch {
    if (Number.isSafeInteger(frame?.id)) output({ id: frame.id, error: 'bridge_request_rejected' })
    else bridge.destroy()
  }
})
bridge.on('close', () => process.exit())
output({ event: 'workerReady', version: 1, credentialSelected: await selectedSource() })
