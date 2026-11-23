// Benchmarks the installed DSH JSONL/Zstd service, independently of Core SQLite.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { TOOL, RESULT, hasReceipt, hasTerminal, indexHistory, lookup, readHistory,
  receiptProof } from '../../aetheria_m0/reconciliation.mjs'

const require = createRequire(new URL('../runtime/package.json', import.meta.url))
const load = name => import(pathToFileURL(require.resolve(name)))
const { Context } = await load('@deepseek-ai/cordis')
const { SESSION_FORMAT_VERSION } = await load('@deepseek-ai/dsh-session')
const persistence = await load('@deepseek-ai/dsh-session-persistence-jsonl')
const sizes = [1000, 10_000, 50_000]
const queries = [4, 32, 128]
const sessions = 3
const runs = 3
const corpusId = (size, slot) => `m0-${size.toString(16).padStart(24, '0')}${slot.toString(16).padStart(8, '0')}`

function corpus(size) {
  const events = []
  const append = (type, data, surfaceOp) => {
    events.push({ type, data, seq: events.length, time: events.length, ...surfaceOp && { surfaceOp } })
  }
  const turns = size / 10
  for (let turn = 1; turn <= turns; turn++) {
    const step = 1
    const final = turn === turns
    const ids = [`call-${turn}-a`, `call-${turn}-b`]
    append('turn/start', { turn })
    append('user/message', { id: `user-${turn}`, role: 'user', source: { kind: 'user' },
      content: [{ type: 'text', text: 'synthetic user prompt ' + 'example '.repeat(16) }] }, 'append')
    append('step/start', { turn, step })
    append('assistant/message', { turn, step, message: { id: `assistant-${turn}`, role: 'assistant', source: { kind: 'model', provider: 'synthetic', model: 'synthetic' },
      content: ids.map(id => ({ type: 'tool-call', id, name: TOOL, arguments: '{}' })) },
    stream: ids.map((id, index) => ({ type: 'tool-call-chunks', time0: 0, index, id,
      name: TOOL, dt: [], args: ['{}'] })) }, 'append')
    for (const callId of ids) append('tool/call', { turn, step, callId, name: TOOL, arguments: '{}' })
    const receipt = (callId, failed) => append('tool/result', { turn, step, message: {
      role: 'tool', id: 'result-' + callId, source: { kind: 'tool', callId }, toolCallId: callId,
      content: [{ type: 'text', text: failed ? 'synthetic failure' : RESULT }], isError: failed,
    }, ...failed && { error: { name: 'FixtureFailure', code: 'FIXTURE_ERROR' } } }, 'append')
    receipt(ids[0], turn % 3 === 0)
    if (final) break // One actual unclosed tail has one durable and one absent receipt.
    receipt(ids[1], turn % 2 === 0)
    append('step/end', { turn, step })
    append('turn/end', { turn, reason: { kind: turn % 4 === 0 ? 'interrupted' : 'completed' } })
  }
  while (events.length < size) {
    events.push({ type: 'benchmark/padding', ignorable: true, data: {}, seq: events.length, time: events.length })
  }
  assert.equal(events.length, size)
  return events
}

async function withStorage(root, action) {
  const ctx = new Context()
  try {
    await ctx.plugin(persistence, { root, compression: 'zstd' })
    return await action(ctx.sessionPersistence)
  } finally {
    await ctx.fiber.dispose()
  }
}

async function seed(root) {
  await withStorage(root, async storage => {
    for (const size of sizes) {
      const events = corpus(size)
      for (let slot = 0; slot < sessions; slot++) {
        const writer = await storage.create({ version: SESSION_FORMAT_VERSION, id: corpusId(size, slot),
          createdAt: 1, delegationDepth: 0, isSeeded: false })
        try {
          await writer.append(events)
          await writer.flush()
        } finally {
          await writer.close()
        }
        if (size === sizes[0] && slot === 0) {
          const reader = await storage.open(corpusId(size, slot), 'read')
          try {
            assert.equal((await reader.read()).events.length, size)
          } finally {
            await reader.close()
          }
        }
      }
    }
  })
}

async function measure(storage, size, quantity, mode) {
  global.gc?.()
  const startMemory = process.memoryUsage()
  let largestHeapBytes = startMemory.heapUsed
  const sampleMemory = () => { largestHeapBytes = Math.max(largestHeapBytes, process.memoryUsage().heapUsed) }
  const stats = { stat_calls: 0, read_opens: 0, read_calls: 0, logical_events_returned: 0,
    read_ms: 0, index_build_ms: 0 }
  const timedRead = async id => {
    const before = performance.now()
    const events = await readHistory({
      stat: async session => { stats.stat_calls++; return storage.stat(session) },
      open: async (session, access) => {
        stats.read_opens++
        const handle = await storage.open(session, access)
        return {
          read: async () => { stats.read_calls++; return handle.read() },
          close: () => handle.close(),
        }
      },
    }, id, { checkPresence: mode === 'per-item' })
    stats.read_ms += performance.now() - before
    assert.equal(events?.length, size, 'expected a validated DSH log of the requested size')
    stats.logical_events_returned += events.length
    sampleMemory()
    return events
  }
  const digest = createHash('sha256')
  const totals = { known: 0, unknown: 0, succeeded: 0, failed: 0, missing: 0 }
  const start = performance.now()
  for (let slot = 0; slot < sessions; slot++) {
    const id = corpusId(size, slot)
    const turnCount = size / 10
    const count = Math.min(quantity, turnCount)
    const targets = Array.from({ length: count }, (_, i) => {
      const turn = 1 + Math.floor(i * (turnCount - 1) / (count - 1))
      return { messageId: `user-${turn}`, turn, terminal: true }
    })
    let index
    if (mode === 'indexed') {
      const events = await timedRead(id)
      const before = performance.now()
      index = indexHistory(events)
      stats.index_build_ms += performance.now() - before
      sampleMemory()
    }
    for (const target of targets) {
      let outcome
      if (mode === 'per-item') {
        outcome = hasTerminal(await timedRead(id), target.messageId)
        for (const call of outcome.toolCalls) {
          call.receipt = receiptProof(hasReceipt(await timedRead(id), { ...target, callId: call.callId }))
        }
      } else {
        outcome = lookup(index, target)
      }
      digest.update(JSON.stringify([
        slot, target.messageId, outcome.turn, outcome.userSeq, outcome.state, outcome.kind, outcome.eventSeq,
        outcome.messages?.map(message => [message.messageId, message.eventSeq, message.text]),
        outcome.toolCalls.map(call => [call.callId, call.eventSeq, call.receipt.state,
          call.receipt.outcome, call.receipt.eventSeq]),
      ]))
      totals[outcome.state]++
      for (const call of outcome.toolCalls) {
        totals[call.receipt.outcome ?? (call.receipt.state === 'succeeded' ? 'succeeded' : 'missing')]++
      }
    }
  }
  return {
    mode, events_per_session: size, sessions, requested_turns_per_session: Math.min(quantity, size / 10),
    ...stats, elapsed_ms: performance.now() - start, outcomes: totals, evidence_sha256: digest.digest('hex'),
    sampled_heap_delta_bytes: largestHeapBytes - startMemory.heapUsed,
    max_rss_kib: process.resourceUsage().maxRSS,
  }
}

if (process.argv[2] === '--measure') {
  const [, , , root, size, quantity, mode] = process.argv
  console.log(JSON.stringify(await withStorage(root, storage => measure(storage, +size, +quantity, mode))))
} else {
  const root = await mkdtemp(join(tmpdir(), 'aetheria-dsh-cold-'))
  try {
    await seed(root)
    const results = []
    for (const size of sizes) {
      for (const quantity of queries) {
        const samples = { 'per-item': [], indexed: [] }
        for (let run = 0; run < runs; run++) {
          const order = run % 2 ? ['indexed', 'per-item'] : ['per-item', 'indexed']
          const pair = order.map(mode => {
            const child = spawnSync(process.execPath, ['--expose-gc', fileURLToPath(import.meta.url),
              '--measure', root, String(size), String(quantity), mode], { encoding: 'utf-8' })
            assert.equal(child.status, 0, child.stderr)
            const result = JSON.parse(child.stdout)
            samples[mode].push(result)
            return result
          })
          assert.deepEqual(pair[0].outcomes, pair[1].outcomes)
          assert.equal(pair[0].evidence_sha256, pair[1].evidence_sha256)
        }
        for (const [mode, group] of Object.entries(samples)) {
          const measured = [...group].sort((a, b) => a.elapsed_ms - b.elapsed_ms)
          if (mode === 'indexed') assert.ok(group.every(result => result.read_calls === sessions))
          results.push({ ...measured[1], samples: group.map(result => ({
            elapsed_ms: result.elapsed_ms, read_ms: result.read_ms, index_build_ms: result.index_build_ms,
            sampled_heap_delta_bytes: result.sampled_heap_delta_bytes, max_rss_kib: result.max_rss_kib,
          })) })
        }
      }
    }
    console.log(JSON.stringify({ storage: 'DSH JSONL+Zstd', dsh: '0.2.2-rc.5',
      sample_runs_per_mode: runs, session_format: SESSION_FORMAT_VERSION, node: process.version, results }, null, 2))
  } finally {
    await rm(root, { recursive: true, force: true })
  }
}
