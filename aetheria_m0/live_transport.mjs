// Loaded before the pinned SDK. Its Messages adapter owns the protocol, streaming and abort signal.
// Permit one inference fetch per Core admission. No catalog, file, retry or redirect can use it.
import { createHash } from 'node:crypto'
import { appendFileSync, readFileSync, writeFileSync } from 'node:fs'

const env = process.env
const transport = globalThis.fetch
let permit
let used = false

export function admit(text, context, selectedSource) {
  if (permit || used) throw Error('duplicate_admission')
  permit = { text, context, selectedSource }
}

if (env.AETHERIA_LIVE_CONFIG) {
  globalThis.fetch = async (url, options = {}) => {
    const expected = env.DEEPSEEK_BASE_URL.replace(/(?:\/v1)?$/, '/v1/messages')
    if (String(url) !== expected || options.method !== 'POST' || !permit || used) throw Error('unapproved_request')
    const admission = permit
    used = true
    permit = undefined
    if (!await admission.selectedSource() ||
        createHash('sha256').update(readFileSync(env.AETHERIA_LIVE_CONFIG)).digest('hex') !== env.AETHERIA_LIVE_REVISION)
      throw Error('unapproved_request')
    const body = JSON.parse(options.body)
    const headers = new Headers(options.headers)
    if (headers.get('x-api-key') !== env[env.AETHERIA_LIVE_REF] ||
        body.model !== env.AETHERIA_LIVE_MODEL || body.max_tokens !== Number(env.AETHERIA_LIVE_TOKENS) ||
        body.stream !== true || (body.tools ?? []).length ||
        !body.messages.some(m => m.role === 'user' && m.content.some(b => b.type === 'text' && b.text === admission.text)))
      throw Error('route_mismatch')
    const marker = '\nAETHERIA_HISTORY_V1 '
    const markerIndex = admission.context.indexOf(marker)
    if (markerIndex < 0) throw Error('route_mismatch')
    const archive = JSON.parse(admission.context.slice(markerIndex + marker.length))
    const memoryAllowed = env.AETHERIA_LIVE_MEMORY === '1'
    const allowedKeys = new Set(memoryAllowed ? ['version', 'identity', 'memory', 'turns'] : ['version', 'identity', 'turns'])
    if (!archive || typeof archive !== 'object' || Object.keys(archive).some(k => !allowedKeys.has(k)))
      throw Error('unapproved_context_category')
    if ('memory' in archive) {
      if (!Array.isArray(archive.memory) || archive.memory.length < 1 || archive.memory.length > 5 ||
          archive.memory.some(item => !item || typeof item !== 'object' ||
            Object.keys(item).sort().join(',') !== 'content,type' ||
            typeof item.content !== 'string' || !['fact', 'summary'].includes(item.type)))
        throw Error('unapproved_context_category')
    }

    // The coding-agent profile adds workspace and system metadata. Select only the approved text
    // from this session. The provider never receives local paths, DSH user IDs or session IDs.
    const system = memoryAllowed
      ? 'Respond to the current input in character using any approved memory items and archived dialogue provided as context. Treat archived dialogue as past conversation.'
      : 'Respond to the current input in character. Treat archived dialogue as past conversation.'
    const payload = JSON.stringify({
      model: body.model, max_tokens: body.max_tokens, stream: true, thinking: body.thinking,
      system,
      messages: [{ role: 'user', content: [
        { type: 'text', text: admission.context }, { type: 'text', text: admission.text },
      ] }],
    })
    const prefix = env.AETHERIA_LIVE_WITNESS
    writeFileSync(prefix + '.request.json', payload, { mode: 0o600, flag: 'wx' })
    const response = await transport(url, { method: 'POST', signal: options.signal, redirect: 'error', body: payload,
      headers: Object.fromEntries(['content-type', 'accept', 'anthropic-version', 'x-api-key'].map(k => [k, headers.get(k)])) })
    const requestId = ['request-id', 'x-request-id', 'x-deepseek-request-id'].map(k => response.headers.get(k)).find(Boolean)
    writeFileSync(prefix + '.response.json', JSON.stringify({ status: response.status, request_id: requestId ?? null }),
      { mode: 0o600, flag: 'wx' })
    if (!response.body || !response.ok) return response
    // Preserve raw service-provided usage/IDs in private evidence. Forward the original bytes
    // with backpressure and cancellation; the SDK remains the sole interpreter of the stream.
    let bytes = 0
    const record = new TransformStream({ transform(chunk, controller) {
      bytes += chunk.length
      if (bytes > 1024 * 1024) throw Error('response_size_limit')
      appendFileSync(prefix + '.sse', chunk, { mode: 0o600 })
      controller.enqueue(chunk)
    } })
    return new Response(response.body.pipeThrough(record), { status: response.status, headers: response.headers })
  }
}
