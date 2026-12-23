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
    validateArchive({ ...doc, persona: [{ ...field, value: '日'.repeat(320) }] }, memory, true)
    assert.throws(() => validateArchive({ ...doc, persona: [field] }, memory, false))
    for (const persona of [null, [], [field, field], Array(9).fill(field), [{ ...field, field: 'emotion' }],
      [{ ...field, origin: 'manual' }], [{ ...field, value: 3 }], [{ ...field, scene: {} }],
      [{ ...field, scene: ' ' }], [{ ...field, value: 'a\nb' }], [{ ...field, value: '日'.repeat(321) }],
      [{ ...field, scene: '\u0085' }]]) {
      assert.throws(() => validateArchive({ ...doc, persona }, memory, true), /unapproved_context_category/)
    }
  }
  assert.throws(() => validateArchive({ ...doc, persona: [field], memory: [] }, false, true))
  assert.throws(() => validateArchive({ ...doc, social: {}, persona: [field] }, true, true))
  assert.throws(() => validateArchive({ ...doc, identity: { ...doc.identity, id: 'local' } }, false, true))
})

test('bound Keychain target is checked again at the Messages send boundary', async () => {
  const { createHash, randomUUID } = await import('node:crypto')
  const { mkdtempSync, rmSync, writeFileSync, realpathSync } = await import('node:fs')
  const { tmpdir } = await import('node:os')
  const { join } = await import('node:path')
  const { DatabaseSync } = await import('node:sqlite')
  const directory = realpathSync(mkdtempSync(join(tmpdir(), 'a17-transport-')))
  const owner = randomUUID()
  const address = 'http://127.0.0.1:8080/local/v1/messages'
  const ref = 'AETHERIA_TRANSPORT_FIXTURE_KEY'
  const config = { version: 2, reply_schema: "natural_chat_v1", role_schema: "semantic_roles_v1", enabled: true, approved_scope: 'grant', endpoint: 'http://127.0.0.1:8080/local/v1',
    provider: 'deepseek-official', model: 'deepseek-flash', credential_ref: ref, max_output_tokens: 40, data_categories: [] }
  const configBytes = JSON.stringify(config)
  const binding = { messages_url: address, provider: config.provider, credential_ref: ref, owner_id: owner,
    host_id: createHash('sha256').update(directory).digest('hex') }
  const env = { [ref]: randomUUID(), AETHERIA_LIVE_CONFIG: join(directory, 'live-route.json'),
    AETHERIA_LIVE_REVISION: createHash('sha256').update(configBytes).digest('hex'), DEEPSEEK_BASE_URL: config.endpoint,
    AETHERIA_LIVE_REF: ref, AETHERIA_LIVE_MODEL: config.model, AETHERIA_LIVE_GRANT: config.approved_scope,
    AETHERIA_TEXT_EPOCH: '1', AETHERIA_SPIKE_SESSION: 'test', AETHERIA_LIVE_TOKENS: '40', AETHERIA_LIVE_WITNESS: join(directory, 'test'), AETHERIA_KEYCHAIN_TARGET: '' }
  const saved = Object.fromEntries(Object.keys(env).map(k => [k, process.env[k]]))
  const fetchBefore = globalThis.fetch
  let outbound = 0
  try {
    Object.assign(process.env, env)
    writeFileSync(env.AETHERIA_LIVE_CONFIG, configBytes)
    const db = new DatabaseSync(join(directory, 'core.sqlite'))
    try {
      db.exec('CREATE TABLE owners(id TEXT,local_slot INTEGER)')
      db.prepare('INSERT INTO owners VALUES (?,1)').run(owner)
    } finally { db.close() }
    const options = { method: 'POST', headers: { 'x-api-key': env[ref], 'x-deepseek-harness-session-id': 'test' },
      body: JSON.stringify({ model: 'deepseek-flash', max_tokens: 40, stream: true,
        messages: [{ role: 'user', content: [{ type: 'text', text: 'fixture' }] }] }) }
    for (const delta of [
      { messages_url: address.replace('http:', 'https:') }, { messages_url: address.replace('127.0.0.1', 'localhost') },
      { messages_url: address.replace('8080', '8081') }, { messages_url: address.replace('/local/', '/another/') },
      { provider: 'other' }, { credential_ref: 'AETHERIA_OTHER_KEY' }, { owner_id: randomUUID() }, { host_id: randomUUID() }, {},
    ]) {
      process.env.AETHERIA_KEYCHAIN_TARGET = JSON.stringify({ ...binding, ...delta })
      globalThis.fetch = async (_, wire) => {
        outbound++
        const { system, messages } = JSON.parse(wire.body)
        assert.equal(system, transport.naturalInstructions(doc))
        assert.equal(messages[0].content[1].text, 'fixture')
        return new Response(null, { status: 204 })
      }
      const transport = await import('../../aetheria_m0/live_transport.mjs?session=' + randomUUID())
      if (!delta.owner_id) transport.installTextHandoff(send => send())
      transport.admit('fixture', '\nAETHERIA_HISTORY_V1 ' + JSON.stringify({ ...doc, local_date: '2026-12-20 周日 上午 08:30' }),
        async () => true, undefined, { schema: config.reply_schema })
      if (Object.keys(delta).length) {
        await assert.rejects(fetch(address, options), /credential_target_mismatch/)
        assert.equal(outbound, 0)
      } else {
        await fetch(address, options)
        assert.equal(outbound, 1)
      }
    }
  } finally {
    globalThis.fetch = fetchBefore
    for (const [key, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[key]
      else process.env[key] = value
    }
    rmSync(directory, { recursive: true })
  }
})

test('scoped DSH at HTTP preparation requires both the admitted turn and the seeded generation', async () => {
  const { DatabaseSync } = await import('node:sqlite')
  const { mkdtempSync, rmSync } = await import('node:fs')
  const { tmpdir } = await import('node:os')
  const { join } = await import('node:path')
  const directory = mkdtempSync(join(tmpdir(), 'a20-outbound-'))
  const path = join(directory, 'core.sqlite')
  const db = new DatabaseSync(path)
  const before = globalThis.fetch
  const saved = [process.env.AETHERIA_CONTEXT_DATABASE, process.env.AETHERIA_SPIKE_SESSION]
  let sends = 0
  try {
    db.exec(`CREATE TABLE context_builds(session TEXT,metadata TEXT);
      CREATE TABLE conversation_contexts(session TEXT, conversation_id TEXT);
      CREATE TABLE conversations(id TEXT,context_generation INTEGER);
      CREATE TABLE conversation_turns(context_session TEXT,context_generation INTEGER);
      INSERT INTO context_builds VALUES ('seed','{"hash":"identical"}');
      INSERT INTO conversation_contexts VALUES ('seed','A');
      INSERT INTO conversations VALUES ('A',1),('B',1);`)
    process.env.AETHERIA_CONTEXT_DATABASE = path
    process.env.AETHERIA_SPIKE_SESSION = 'seed'
    globalThis.fetch = () => ++sends
    await import('../../aetheria_m0/live_transport.mjs?outbound-reset-fixture')
    const send = () => fetch('http://127.0.0.1:1/v1/messages', { method: 'POST' })
    await assert.rejects(send(), /context_reset/)
    db.exec("INSERT INTO conversation_turns VALUES ('seed',1); UPDATE conversations SET context_generation=2 WHERE id='B'")
    assert.equal(await send(), 1)
    db.exec("UPDATE conversations SET context_generation=2 WHERE id='A'")
    await assert.rejects(send(), /context_reset/)
    db.exec("UPDATE conversation_turns SET context_generation=2")
    await assert.rejects(send(), /context_reset/)
    assert.equal(sends, 1)
  } finally {
    db.close()
    globalThis.fetch = before
    for (const [i, key] of ['AETHERIA_CONTEXT_DATABASE', 'AETHERIA_SPIKE_SESSION'].entries()) {
      if (saved[i] === undefined) delete process.env[key]
      else process.env[key] = saved[i]
    }
    rmSync(directory, { recursive: true, force: true })
  }
})

test('v2 route controls thinking independently of the delivery limit', async () => {
  const { generationOptions } = await import('../../aetheria_m0/live_transport.mjs')
  const schema = 'natural_chat_v1'
  const config = { version: 2, model: 'deepseek-flash', reply_schema: schema, role_schema: 'semantic_roles_v1' }
  const payload = { thinking: { type: 'disabled' } }
  assert.deepEqual(generationOptions(config, schema, payload),
    { thinking: { type: 'enabled' }, output_config: { effort: 'max' } })
  assert.deepEqual(generationOptions({ ...config, thinking: 'disabled' }, schema, {}), payload)
  for (const effort of ['low', 'high', 'max']) {
    assert.deepEqual(generationOptions({ ...config, thinking_effort: effort }, schema, {}),
      { thinking: { type: 'enabled' }, output_config: { effort } })
  }
  assert.throws(() => generationOptions(config, 'grounded_reply_v1', {}))
  assert.throws(() => generationOptions({ ...config, thinking_effort: 'bogus' }, schema, {}))
  assert.throws(() => generationOptions({ version: 1 }, schema, payload))
  for (const old of ['grounded_reply_v1', 'grounded_reply_v2', 'grounded_reply_v3'])
    assert.throws(() => generationOptions({ ...config, reply_schema: old }, old, payload))
})

test('private thinking never reaches v2 witness even across fragmented UTF-8 and CRLF', async () => {
  const { publicEvents } = await import('../../aetheria_m0/live_transport.mjs')
  const events = [
    { type: 'content_block_start', index: 0, content_block: { type: 'thinking', thinking: '私有样本' } },
    { type: 'content_block_delta', index: 0, delta: { type: 'thinking_delta', thinking: '私有片段' } },
    { type: 'content_block_delta', index: 0, delta: { type: 'signature_delta', signature: '私有签名' } },
    { type: 'content_block_delta', index: 1, delta: { type: 'text_delta', text: '公开内容💡' } },
    { type: 'message_delta', delta: { stop_reason: 'max_tokens' }, usage: { output_tokens: 3000 } },
    { type: 'message_stop' },
  ]
  const stream = events.map(e => 'event: '+e.type+'\r\ndata: '+JSON.stringify(e)+'\r\n\r\n').join('')
  async function filter(raw) {
    const bytes = new TextEncoder().encode(raw)
    const source = new ReadableStream({ start(c) {
      for (const byte of bytes) c.enqueue(Uint8Array.of(byte))
      c.close()
    } })
    return new Response(source.pipeThrough(publicEvents())).text()
  }
  const output = await filter(stream)
  assert.ok(!output.includes('私有'))
  events[0].content_block.thinking = events[1].delta.thinking = events[2].delta.signature = ''
  assert.deepEqual(output.trim().split('\n\n').map(e => JSON.parse(e.split('data: ')[1])), events)
  await assert.rejects(filter('data: {"type":"message_stop"}\n'))
  await assert.rejects(filter('data: {bad}\n\n'))
  const stop = 'data: {"type":"message_stop"}'
  await assert.rejects(filter(stop + '\r\r'))
  assert.equal(await filter(stop + '\r\r: close\n'), stop + '\n\n')
  assert.equal(await filter(': heartbeat\r\r' + stop + '\r\n\r\n'), stop + '\n\n')
})

test('V2 reads large private streams with a separate bounded input budget', async () => {
  const { publicEvents } = await import('../../aetheria_m0/live_transport.mjs')
  const frame = 'data: ' + JSON.stringify({ type: 'content_block_delta',
    delta: { type: 'thinking_delta', thinking: 'private'.repeat(1024) } }) + '\n\n'
  const stop = 'data: {"type":"message_stop"}\n\n'
  const filtered = await new Response(new Response(frame.repeat(160) + stop).body.pipeThrough(publicEvents())).text()
  assert.ok(filtered.endsWith(stop) && !filtered.includes('private'))
  await assert.rejects(new Response(new Response(frame.repeat(1200)).body.pipeThrough(publicEvents())).text(),
    /raw_input_limit/)
})

test('local counters alone diagnose overflow before writing the offending chunk', async () => {
  const { publicEvents, witnessEvents } = await import('../../aetheria_m0/live_transport.mjs')
  for (const [cause, limit] of [['response_size_limit', 1048576], ['http_error_body_limit', 65536],
    ['raw_input_limit', 8388608]]) {
    for (const delta of [-1, 0, 1]) {
      let written = 0
      const w = { body: { write(chunk) { written += chunk.byteLength } } }
      const raw = cause === 'raw_input_limit'
      const stream = raw ? publicEvents(w) : witnessEvents(w, cause === 'response_size_limit')
      const source = new ReadableStream({ start(c) {
        c.enqueue(new Uint8Array(limit - 3).fill(raw ? 10 : 97))
        c.enqueue(new Uint8Array(3 + delta).fill(10))
        c.close()
      } })
      const read = new Response(source.pipeThrough(stream)).arrayBuffer()
      if (delta > 0) {
        await assert.rejects(read, { message: cause })
        assert.deepEqual(w.overflow, { cause, limit })
        assert.ok(w.failed)
      } else {
        await read
        assert.equal(w.overflow, undefined)
      }
      if (!raw) assert.equal(written, delta > 0 ? limit - 3 : limit + delta)
    }
  }
  const w = {}
  await assert.rejects(new Response(new Response('data: response_size_limit\n\n').body
    .pipeThrough(publicEvents(w))).text())
  assert.equal(w.overflow, undefined)
})

test('natural chat isolates read-only context and has no citation protocol', async () => {
  const { generationOptions, naturalInstructions, validMemory } = await import('../../aetheria_m0/live_transport.mjs')
  const schema = 'natural_chat_v1'
  const grant = { version: 2, model: 'deepseek-flash', reply_schema: schema,
    role_schema: 'semantic_roles_v1', thinking_effort: 'low' }
  assert.deepEqual(generationOptions(grant, schema, {}).output_config, { effort: 'low' })
  for (const change of [{ public_chars: 1 }, { role_schema: null }, { reply_schema: 'grounded_reply_v3' }])
    assert.throws(() => generationOptions({ ...grant, ...change }, schema, {}))
  const memory = { type: 'summary', content: '小林计划旅行',
    event: { actor: 'external', phase: 'planned', follow_up: true } }
  assert.ok(validMemory(memory, true))
  assert.ok(!validMemory(memory, false))
  for (const change of [{ actor: 'p1' }, { phase: 'completed' }, { subject_id: 'local' }, { follow_up: 'yes' }])
    assert.ok(!validMemory({ ...memory, event: { ...memory.event, ...change } }, true))
  const empty = naturalInstructions({ ...doc, turns: [] })
  assert.doesNotMatch(empty, /turns|identity|memory|近期对话|熟悉的人和事/)
  assert.doesNotMatch(naturalInstructions({ ...doc, turns: [] }, true), /无匹配条目|缺证时/)
  const thread = { ...doc, turns: [], companionship: { recent: [{ summary: '晚安' }] } }
  assert.match(naturalInstructions(thread, true), /已回应表示当时接过话/)
  const followup = naturalInstructions({ ...thread, turns: [{ entries: [] }] }, true)
  assert.doesNotMatch(followup, /已回应表示当时接过话/)
  assert.match(followup, /不要再打招呼.*不换说法催问/)
  assert.match(followup, /只说自己的不确定/)
  assert.ok(followup.includes('自己的不确定，到此为止'))
  assert.doesNotMatch(naturalInstructions({ ...thread, episodes: [{}] }, true), /完整回复只说一句/)
  assert.match(followup, /不延续旧争辩/)
  const afterQuestion = naturalInstructions({ ...thread, turns: [{ entries: [
    { role: 'user', text: '回来了。' }, { role: 'assistant', text: '有消息了吗？' },
  ] }] }, true)
  assert.match(afterQuestion, /不要接连发问/)
  assert.match(afterQuestion, /不追问细节/)
  assert.doesNotMatch(followup, /不要接连发问/)
  assert.match(empty, /【本轮输入】/)
  assert.match(naturalInstructions({ ...doc, turns: [], episodes: [{}] }, true), /相关摘录不等于命中/)
  assert.match(empty, /街道和门牌号/)
  assert.match(empty, /不要提及内部结构/)
  assert.match(empty, /不能猜测具体答案/)
  const system = naturalInstructions({ ...doc, turns: [{ entries: [{role: 'user', text: '测试'}] }], memory: [memory] })
  for (const label of ['角色基础设定', '熟悉的人和事', '近期对话', '只读', '回执', '用户自己改期', '区分原定日期和新日期', '禁止用任何标签或占位符包裹回复'])
    assert.ok(system.includes(label))
  assert.match(system, /全部属于第三方/)
  const own = { ...memory, content: '我订票', event: { ...memory.event, actor: 'owner' } }
  const mixed = naturalInstructions({ ...doc, turns: [], memory: [own, memory] })
  assert.match(mixed, /保留原有姓名/)
  assert.doesNotMatch(mixed, /全部属于第三方|我订票|小林/)
  assert.doesNotMatch(naturalInstructions({ ...doc, turns: [], memory: [own] }), /保留原有姓名|全部属于第三方/)
  for (const prompt of [empty, system, mixed]) {
    assert.match(prompt, /不得编造共同经历或第三方互动/)
    assert.match(prompt, /不要断言用户从未提过/)
    assert.match(prompt, /只在开头写一次/)
    assert.match(prompt, /不要写结束标签/)
    for (const label of ['neutral','happy','surprised','shy','pout','annoyed','warm_laugh','serious','sad','comfort'])
      assert.ok(prompt.includes('<face:' + label + '>'))
    assert.ok(!prompt.includes('</'))
    assert.match(prompt, /不能猜测具体答案/)
    assert.match(prompt, /实时天气/)
  }
  assert.doesNotMatch(system, /测试|小林|JSON|grounded_reply|evidence_id|basis|quote/)
})

test('natural reply header is separated before speech and the durable witness', async () => {
  const { publicEvents } = await import('../../aetheria_m0/live_transport.mjs')
  for (const label of ['neutral','happy','surprised','shy','pout','annoyed','warm_laugh',
    'serious','sad','comfort','BAD','sad ','x'.repeat(200),null]) {
    const values = []
    const header = label === null ? '' : '<face:' + label + '>'
    const chunks = [...header, '测试正文']
    const raw = chunks.map(text => 'data: ' + JSON.stringify({
      type: 'content_block_delta', delta: { type: 'text_delta', text },
    }) + '\n\n').join('')
    const stream = new Response(raw).body.pipeThrough(publicEvents({}, value => values.push(value)))
    const output = await new Response(stream).text()
    const text = output.trim().split('\n\n').map(line => JSON.parse(line.slice(6)).delta.text).join('')
    assert.equal(text, '测试正文')
    assert.deepEqual(values, !label || ['BAD','sad '].includes(label) || label.length > 64 ? [] : [label])
  }
})

test('one separator belongs only to a recognized initial expression', async () => {
  const { publicEvents } = await import('../../aetheria_m0/live_transport.mjs')
  for (const [input, expected] of [['<face:happy>：好', '好'], ['<face:sad> :好', '好'],
    ['<face:happy>::正文', ':正文'], [':正文', ':正文'], ['正文<face:happy>：好', '正文：好']]) {
    const raw = [...input].map(text => 'data: ' + JSON.stringify({
      type: 'content_block_delta', delta: {type: 'text_delta', text}
    }) + '\n\n').join('')
    const stream = new Response(raw).body.pipeThrough(publicEvents({}, () => {}))
    const text = (await new Response(stream).text()).trim().split('\n\n')
      .map(frame => JSON.parse(frame.slice(6)).delta.text).join('')
    assert.equal(text, expected)
  }
})

test('audit the original public prefix and consume one initial separator across SSE cuts', async () => {
  const { publicEvents } = await import('../../aetheria_m0/live_transport.mjs')
  for (const [input, expected] of [
    ['<face:neutral>：正文', '正文'], ['<face:neutral> ： \t正文', '正文'],
    ['<face:neutral>\n：\r\n正文', '正文'], ['<face:neutral> \n: \n:正文', ':正文'],
    ['<face:neutral> \n正文：保留', '正文：保留'], ['<face:neutral> ：', ''],
    ['<face:unknown> ：正文', ' ：正文'], ['<happy>：正文', '：正文'],
    ['：开场', '：开场'], ['\n: 正文', '\n: 正文'], ['正文：原样', '正文：原样'],
  ]) {
    for (let i = 0; i <= input.length; i++) {
      const parts = [input.slice(0, i), input.slice(i)]
      const frames = [
        {type:'content_block_start', content_block:{type:'text', text:parts[0]}},
        {type:'content_block_delta', delta:{type:'thinking_delta', thinking:'private'}},
        {type:'content_block_delta', delta:{type:'text_delta', text:''}},
        {type:'content_block_delta', delta:{type:'text_delta', text:parts[1]}},
        {type:'message_stop'},
      ]
      const raw = frames.map(e => 'data: '+JSON.stringify(e)+'\n\n').join('')
      const w = {}
      const stream = new Response(raw).body.pipeThrough(publicEvents(w, () => {}))
      const wire = await new Response(stream).text()
      assert.deepEqual(w.rawPrefix, parts.filter(Boolean))
      assert.ok(!wire.includes('private'))
      const out = wire.trim().split('\n\n').map(line => JSON.parse(line.slice(6)))
      assert.equal(out.map(e => e.delta?.text ?? e.content_block?.text ?? '').join(''), expected)
    }
  }
})

test('ambiguous natural speech prefix is preserved when it is not a header', async () => {
  const { publicEvents } = await import('../../aetheria_m0/live_transport.mjs')
  for (const chunks of [['<'], ['<', 'face'], [' <', 'fare>'], [' ', 'hello']]) {
    const events = chunks.map(text => ({ type:'content_block_delta', delta:{ type:'text_delta', text } }))
    events.push({ type:'content_block_stop' })
    const raw = events.map(e => 'data: '+JSON.stringify(e)+'\n\n').join('')
    const filtered = new Response(raw).body.pipeThrough(publicEvents({}, assert.fail))
    assert.equal(await new Response(filtered).text(), raw)
  }
})

test('isolated turns receive retention guidance only in the system message', async () => {
  const { naturalInstructions, validateArchive } = await import('../../aetheria_m0/live_transport.mjs')
  const isolated = {version: 1, turns: [], local_date: '2026-12-20 周日 上午 08:30',
    identity: {display_name: 'Fixture', description: '', language: 'zh'}, no_retention: true}
  validateArchive(isolated, true, false, false, true)
  assert.match(naturalInstructions(isolated), /整条不写入长期记忆/)
  for (const input of [isolated, {...isolated, no_retention: false}]) {
    const system = naturalInstructions(input)
    for (const rule of ['不邀请重述', '不复述编号', '你的搭档', '不编造数量', '异步回执'])
      assert.ok(system.includes(rule))
    assert.doesNotMatch(system, /单独再说一次/)
  }
  assert.throws(() => validateArchive({...isolated, memory: []}, true, false, false, true))
  assert.throws(() => validateArchive({...isolated, no_retention: 'yes'}, true, false, false, true))
})
test('save settings select fixed instructions only on approved memory routes', async () => {
  const { naturalInstructions } = await import('../../aetheria_m0/live_transport.mjs')
  const base = { ...doc, local_date: '2026-12-20 周日 上午 08:30' }
  assert.ok(naturalInstructions(base).includes('未授权读取长期记忆'))
  assert.ok(naturalInstructions(base, true).includes('没有自动保存依据'))
  for (const [save_mode, label] of [['conditional', '有条件的自动保存'], ['review', '候选需要审核']]) {
    const archive = { ...base, save_mode }
    validateArchive(archive, true, false, false, true)
    assert.throws(() => validateArchive(archive, false, false, false, true))
    assert.throws(() => validateArchive(archive, true, false))
    const system = naturalInstructions(archive, true)
    assert.ok(system.includes(label) && system.includes('尚无本轮写入回执'))
  }
  for (const save_mode of ['saved', true, {}, null])
    assert.throws(() => validateArchive({ ...base, save_mode }, true, false, false, true))
})

test('strip repeated face controls across bytes, text blocks and intervening frames', async () => {
  const { publicEvents } = await import('../../aetheria_m0/live_transport.mjs')
  for (const [input, expected, expression] of [
    ['<pout>甲<happy>乙</face:happy>', '甲乙', []],
    ['<face:sad>甲<face:happy><face:unknown>乙</face>', '甲乙', ['sad']],
    ['甲<face:happy>乙<3 <fax> <face', '甲乙<3 <fax> <face', []],
    ['甲<face:unfinished', '甲', []],
    ['<<happy>甲</happy><face:bad>末尾', '<甲末尾', []],
  ]) {
    for (let i = 0; i <= input.length; i++) {
      const values = []
      const events = [
        { type:'content_block_start', content_block:{ type:'text', text:input.slice(0, i) } },
        { type:'content_block_stop' }, { type:'ping' },
        { type:'content_block_start', content_block:{ type:'text', text:'' } },
        ...[...input.slice(i)].map(text => ({ type:'content_block_delta', delta:{ type:'text_delta', text } })),
        { type:'message_stop' },
      ]
      const raw = events.map(e => 'data: '+JSON.stringify(e)+'\r\n\r\n').join('')
      const source = new ReadableStream({start(c) {
        for (const b of new TextEncoder().encode(raw)) c.enqueue(Uint8Array.of(b))
        c.close()
      }})
      const out = await new Response(source.pipeThrough(publicEvents({}, v => values.push(v)))).text()
      const frames = out.trim().split('\n\n').map(line => JSON.parse(line.slice(6)))
      assert.deepEqual(frames.map(e => e.type), events.map(e => e.type))
      assert.equal(frames.map(e => e.delta?.text ?? e.content_block?.text ?? '').join(''), expected)
      assert.deepEqual(values, expression)
    }
  }
})

test('paired excerpts retain speaker order and Flash uses a compact scheduling rule', async () => {
  const { naturalInstructions, validateArchive } = await import('../../aetheria_m0/live_transport.mjs')
  const pair = [{role: 'user', text: '推荐一本书'}, {role: 'assistant', text: '《夜航》'}]
  const archive = {...doc, turns: [], local_date: '2026-12-20 周日 上午 08:30',
    episodes: [{kind: 'excerpt', day: '2026-12-18', excerpts: [pair]}]}
  validateArchive(archive, true, false, false, true)
  const system = naturalInstructions(archive, true)
  assert.match(system, /只有明确托付/)
  assert.match(system, /你的建议和猜测绝不算对方/)
  assert.doesNotMatch(system, /不保证准点|最好自己设/)
  pair.reverse()
  assert.throws(() => validateArchive(archive, true, false, false, true))
  pair.pop()
  assert.throws(() => validateArchive(archive, true, false, false, true))
})

test('a pause can end the exchange without limiting explicit multi-subject recall', async () => {
  const { naturalInstructions } = await import('../../aetheria_m0/live_transport.mjs')
  for (const turns of [[], [{entries: [{role: 'assistant', text: '要出门吗？'}]}]]) {
    const prompt = naturalInstructions({ turns }, true)
    assert.ok(prompt.includes('不回到旧话题'))
    assert.ok(prompt.includes('跨窗回溯时不限一件'))
    assert.ok(prompt.includes('上一轮实际说了什么'))
    assert.equal(prompt.includes('我有点记不清啦'), false)
  }
})

test('coverage binds only admitted positions to the current turn', async () => {
  const { coverage } = await import('../../aetheria_m0/live_transport.mjs')
  const archive = { turns: [], memory: [{content: '下周去取画框'}, {content: '喜欢浅烘咖啡'}],
    episodes: [{excerpts: [[{role:'assistant', text:'我曾推荐过青石馆'}]]}] }
  assert.deepEqual(coverage(archive, '青石馆取画框是哪天？'),
    {status:'direct_span', direct:{memory:[1], episodes:[1], turns:[]}})
  assert.equal(coverage(archive, '我的相机型号呢？').status, 'uncovered')
})

test('one typed state with exclusive strategy, never an arbitrary tone list', () => {
  const check = state => validateArchive({...doc, local_date:'2026-12-20 周日 上午 08:30',
    companionship:{recent:[], state}}, true, false, false, true)
  check({boundary:'明确界限', rhythm:'放慢', approach:'先听'})
  check({choice:'保留独立判断'})
  for (const bad of [[], null, {tone:[]}, {choice:'a',approach:'b'}, {distance:'<tag>'}, {style:1}])
    assert.throws(() => check(bad))
})

test('next calendar week follows the local civil day, including across year boundaries', async () => {
  const { naturalInstructions } = await import('../../aetheria_m0/live_transport.mjs')
  for (const local_date of ['2026-12-21 周一 下午 14:00', '2026-12-27 周日 下午 14:00']) {
    const archive = { turns: [], local_date }
    assert.ok(!naturalInstructions(archive, true).includes('下周日历'))
    for (const phase of ['planned', 'cancelled']) {
      const text = naturalInstructions({ ...archive, memory: [{ content: '安排', event: { phase } }] }, true)
      for (const label of ['周一 2026-12-28', '周六 2027-01-02', '周日 2027-01-03'])
        assert.ok(text.includes(label))
    }
  }
})
