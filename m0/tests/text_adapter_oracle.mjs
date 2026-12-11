// Replay bounded synthetic bytes through the public API of the pinned SDK.
import { readFileSync, realpathSync } from 'node:fs'
import { publicPackage } from '../../aetheria_m0/dsh_packages.mjs'
import { terminalCause } from '../../aetheria_m0/reconciliation.mjs'

const cli = realpathSync(process.argv[2])
const { DeepSeekAdapter, resolveAdapterOptions } = await publicPackage(cli, '@deepseek-ai/dsh-llm-deepseek')
const model = 'deepseek-v4-flash'
const baseURL = 'http://127.0.0.1:1'
const options = resolveAdapterOptions({ baseURL, models: [{ id: model }], streamIdleTimeoutMs: 500 })
const provider = new DeepSeekAdapter({
  options: () => options, resolveAuth: async () => ({ headers: {} }), resolveUserId: () => 'fixture',
  prepareExtensions: async () => ({ fields: {}, accept: async () => {} }),
})

const results = []
for (const fixture of JSON.parse(readFileSync(0, 'utf8'))) {
  let sends = 0
  globalThis.fetch = async (url, request) => {
    if (String(url) !== baseURL + '/v1/messages' || request.method !== 'POST' || ++sends !== 1)
      throw Error('unexpected fixture fetch')
    return new Response(Buffer.from(fixture.body, 'base64'), { status: fixture.status })
  }
  const text = new Map()
  let prefix = '', code = null, cause = null, usage = null, finish = null
  try {
    for await (const part of provider.stream({
      provider: 'deepseek-official', model, reasoningEffort: 'off', maxTokens: 128,
      messages: [{ role: 'user', content: [{ type: 'text', text: 'fixture' }] }],
    })) {
      if (part.type === 'text-delta') prefix += part.text
      if (part.type === 'block-end' && part.block.type === 'text') text.set(part.index, part.block.text)
      if (part.type === 'usage') usage = part.usage
      if (part.type === 'finish') finish = part.reason.kind
    }
  } catch (error) {
    code = error.code
    cause = terminalCause({ kind: 'error', error })
  }
  if (sends !== 1) throw Error('missing fixture fetch')
  results.push({ code, cause, usage, finish, prefix,
    text: [...text].sort(([left], [right]) => left - right).map(([, block]) => block).join('') })
}
process.stdout.write(JSON.stringify(results))
