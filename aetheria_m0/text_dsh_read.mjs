// The same pinned storage backend and evidence projection as the A40 bridge.
// This process mounts only session persistence. It has no agents or tools.
import { publicPackage } from './dsh_packages.mjs'
import { readFileSync } from 'node:fs'
import { indexHistory, lookup, readHistory } from './reconciliation.mjs'

globalThis.fetch = () => { throw Error('offline_reader') }
const cli = process.argv[2]
const { Context } = await publicPackage(cli, '@deepseek-ai/cordis')
const storage = await publicPackage(cli, '@deepseek-ai/dsh-session-persistence-jsonl')
const {root, session, targets} = JSON.parse(readFileSync(0,'utf8'))
if (!/^m0-[a-f0-9]{32}$/.test(session) || targets.length > 24) throw Error('bad_target')
const ctx = new Context()
try {
  const fiber = ctx.plugin(storage,{root})
  await fiber.await()
  const events = await readHistory(ctx.sessionPersistence, session)
  const index = events && indexHistory(events)
  process.stdout.write(JSON.stringify(index ? targets.map(target => lookup(index,target)) : []))
} finally {
  await ctx.fiber.dispose()
}
