// Ephemeral pointers into the already admitted turn list. Cues are search
// hints, never facts. In particular, no dialogue text becomes system text.
const markers = [
  ['提议', /提议|建议|提出|主张/],
  ['意愿', /愿意|乐意|想要/],
  ['承诺', /答应|承诺|保证/],
  ['转述', /说|告诉|转告|听说|回了|回复|发来/],
  ['接收', /收到|签收|收下|拿到/],
  ['未来', /打算|准备|计划|改天|回头|等会|一会儿再|稍后|下周|明[天早晚]|周末|今晚|晚上|晚点|待会/],
  ['否定用语', /还没|尚未|没(?:有)?[\u4e00-\u9fff]{1,6}(?:过|呢|[。，”])|从没/],
]
const quotes = /“[^”]*”|「[^」]*」|‘[^’]*’|"[^"]*"/gu
const hypothetical = /^(?:所以|那就|也就是说|假如|如果|要是|假设|万一|比如|会不会|是不是|难道)/
const asks = /谁|哪位|哪个人|是否|有没有|了没|是吗|对[吧吗]|吗|[？?]/

function questions(text) {
  const plain = text.replace(quotes, '')
  const result = []
  for (const part of plain.split(/[，,。；！!、\n]/u)) {
    if (!asks.test(part)) continue
    if (/谁[也都]/.test(part)) continue
    if (/谁|哪位|哪个人/.test(part)) {
      if (/提议|提出|想的|主意|建议|想到|先说/.test(part)) result.push('提议')
      else if (/答应|承诺|保证/.test(part)) result.push('承诺')
      else if (/愿意|乐意/.test(part)) result.push('意愿')
      else if (/说的|告诉|转述|转告/.test(part)) result.push('出处')
      else result.push('执行')
    } else if (/已经|过|还没|没有|没做|了吗|了没|收到|怎么知道|能确定|凭什么|对[吧吗]|有没有|是不是|最后|结果/.test(part)) {
      result.push('结果')
    }
  }
  return result.slice(0, 6)
}

function sourceStatements(text) {
  // Keep assertions before a follow-up question. A question inside quoted
  // speech is not an assertion by its reporter.
  const quoted = []
  const masked = text.replaceAll('\0', ' ').replace(quotes, q => {
    quoted.push(asks.test(q) ? '' : q)
    return '\0'
  })
  let index = 0
  const statements = []
  for (const sentence of masked.split(/(?<=[。！？!?；\n])/u)) {
    let conditional = false
    for (const clause of sentence.split(/[，,]/u)) {
      const restored = clause.replaceAll('\0', () => quoted[index++])
      if (hypothetical.test(clause.trim())) conditional = true
      if (!conditional && !asks.test(clause)) statements.push(restored)
    }
  }
  return statements
}

// Compare a short prospective predicate with an aspect-marked question.
// Never infer an actor from proximity. A competing account (including an
// explicit denial) vetoes the hint. A proposal alone is not such an account.
const prospective = /(?<!昨|前天|昨天|上个)(?:打算|准备|计划|改天|回头|等会儿?|一会儿|稍后|下周[一二三四五六日]?|明[天早晚]|周末|今晚|晚上|晚点|待会儿?)(?:再|会|要|去|接着|一起|就)*([\u4e00-\u9fff]{1,4})(?=[，。！？、；”」’",.!?\s]|$)/gu

function matchesPlan(statements, question, otherAccounts) {
  const query = question.replace(quotes, '').split(/[。！!；\n]/u).at(-1)
  if (!asks.test(query)) return false
  const hints = new Set()
  for (const statement of statements) {
    for (const [, action] of statement.matchAll(prospective)) {
      if (/[过了没完好着的]/u.test(action)) continue
      if (query.includes(action + '过') || query.includes(action + '了') ||
          query.includes('没' + action) || query.includes('没有' + action)) hints.add(action)
    }
  }
  if (hints.size !== 1) return false
  const [action] = hints
  if (otherAccounts.some(s => s.includes(action))) return false
  return statements.every(statement => {
    const rest = statement.replace(prospective, '')
    const first = rest.indexOf(action)
    if (first === -1) return true
    // Exempt only clear intent preceding the predicate in the same clause.
    // Keep even a proposed action ambiguous if the clause also reports a result.
    const intent = /提议|建议|打算|愿意|想让|希望|计划/u.test(rest.slice(0, first))
    return intent && !/[过了没未]|已经|后来|其实|先前|之前|结果|确实|昨[天晚]/u.test(rest)
  })
}

export function attributionPlan(turns, text, memory = []) {
  if (!text || /你是谁|我是谁|换你|你会怎么|你觉得|建议我|怎么办|帮我写|怎么写|帮我查/.test(text)) return null
  const tasks = questions(text)
  if (!tasks.length) return null
  const sources = []
  // Other admitted accounts can veto the plan-only hint, never generate it.
  const statements = []
  const start = Math.max(0, turns.length - 6)
  for (let i = start; i <= turns.length; ++i) {
    const entries = i === turns.length ? [{ role: 'user', text }] : turns[i].entries
    for (const { role, text: message } of entries) {
      if (role === 'assistant') {
        if (tasks.includes('提议') && /建议|不如|可以|我会|先问|要不|或者/.test(message)) {
          sources.push({ turn: i + 1, role, cues: ['建议线索'] })
        }
        continue
      }
      const parts = sourceStatements(message)
      statements.push(...parts)
      const cues = markers.filter(([, re]) => parts.some(s => re.test(s))).map(([tag]) => tag)
      if (cues.length) sources.push({ turn: i + 1, role, cues })
    }
  }
  if (!sources.length && tasks.length === 1 && !/怎么知道|凭什么|收到|答应|执行|寄出|发了|谁提/.test(text)) return null
  const otherAccounts = memory.map(m => m.content)
  for (const t of turns.slice(0, start)) {
    for (const e of t.entries) if (e.role === 'user') otherAccounts.push(e.text)
  }
  const plannedAction = tasks.includes('结果') && matchesPlan(statements, text, otherAccounts)
  return { questions: tasks, sources, plannedAction }
}

export function attributionInstructions(plan) {
  const positions = plan.sources.map(s =>
    (s.role === 'user' ? '用户' : '助手') + s.turn + '可能涉及' + s.cues.join('、'))
  return '这次是在核对事实。按原问题逐个回答，别列分析过程。先在心里核对每个人每一步，分别找原话。'
    + '待核方向依次为' + plan.questions.join('、') + '。'
    + (positions.length ? '按历史从1开始计，当前是最后一轮。检索提示（可能误判，不作证据）' + positions.join('，') + '。' : '')
    + '以用户陈述和获准记录为准，区别问句和断言。转述保留消息来源。先核对姓名再核对动作，不补性别、说话人或回复对象。'
    + '你之前的回答只能证明你自己说过什么，不能证明现实经过。消息挨着不表示回的是它。'
    + (plan.questions.includes('提议') ? '每个主意单独溯源，谁最早建议和谁动手分开答。你若提过就认领，没找到就说不清，不能用执行者代替。' : '')
    + '意愿、明确答应和实际完成是三件事。说到哪步就保留到哪步，不降级也不升级。一个人的动作不能代表其他人或整体。'
    + '尤其要检验否定句。先分别找同一人同一步做过和没做过的直接证据，两边都没有就说无法判断。'
    + (plan.plannedAction
      ? '时间核对提示：问题里的动作与将来的计划相匹配。优先回答过去是否做过，先看有没有独立于计划的原话；若没有，此项结论为未知。禁止用已经发生或还没发生作结论，也别先附和问题里的猜测。'
      : '计划与此前做过、从未做过都相容。若另有明确进展，按进展回答。')
}
