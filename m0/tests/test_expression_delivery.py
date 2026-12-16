"""A-only experiment, no media authority and no changes to Workshop wire."""
from dataclasses import dataclass, replace
from hashlib import sha256
from types import SimpleNamespace
import unittest

from aetheria_m0.core import Core
from aetheria_m0.identity import now_ms
from aetheria_m0.meaning import present_feeling
from aetheria_m0.store import Store, Rejected
from m0.tests.test_identity_conversation import new_conversation, complete


@dataclass(frozen=True)
class Suggestion:
    command_id: str
    reply_id: str
    expires_at: int
    kind: str
    maximum: str = 'low'


@dataclass(frozen=True)
class Frame:
    reply_id: str
    text: str
    suggest: Suggestion | None


class Probe:
    """In-process, single-submission fixture. No history enumeration.
    Register before submit and sample only after the outer transaction.
    """
    def __init__(self, core, binding, op):
        self.core, self.binding, self.op = core, dict(binding), op
        self.epoch = core.generation
        self.retired = core.store.get(op) is not None
        self.command = self.frame = None
        self.recipient = core.effective_recipient
        self.taken = False

    def edit(self, source):
        if source in ('typed', 'paste', 'composition_commit'):
            self.taken = True

    async def commit(self):
        if self.retired or self.command or self.core.store.db.in_transaction:
            return
        command = await self.core.command(self.binding)
        row = self.core.store.get(self.op)
        if (not row or row['turn_state'] != 'completed' or not row['response']
                or command.get('operation') != self.op or command['turn_id'] != row['turn_id']
                or self.epoch != command['core_epoch'] or self.core.effective_recipient != self.recipient):
            return
        self.command = command
        text = row['response']
        reply = sha256((self.op + '\0' + text).encode()).hexdigest()
        hint = None
        if present_feeling(text):
            # Only a complete visible experience, never a joined phrase,
            # unreviewed prefix, inferred mood or the suppressed response.
            for kind, predicates in (('interest', ('好奇',)), ('joy', ('高兴', '开心')),
                                     ('regret', ('遗憾', '惋惜'))):
                if text[:-1].removesuffix('的').endswith(predicates):
                    hint = Suggestion(command['command_id'], reply, command['expires_at'], kind)
                    break
        self.frame = Frame(reply, text, hint)

    async def sample(self, offered=None, *, eligible=True, quiet=False, now=None):
        if self.retired or not self.frame:
            return None
        current = now_ms() if now is None else now
        request = dict(self.binding, method='workshop_validate')
        for key in ('command_id', 'operation', 'turn_id', 'core_epoch'):
            request[key] = self.command[key]
        try:
            valid = await self.core.command(request)
        except Rejected:
            valid = {}
        row = self.core.store.get(self.op)
        if (not valid.get('valid') or not eligible or quiet or self.taken
                or current >= self.command['expires_at'] or not row
                or self.core.effective_recipient != self.recipient
                or self.epoch != self.core.generation
                or row['response'] != self.frame.text or row['turn_state'] != 'completed'):
            self.retired = True
            return None
        if (type(offered) is not Suggestion or offered != self.frame.suggest
                or offered.expires_at <= current):
            return replace(self.frame, suggest=None)
        return self.frame


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(':memory:')
        self.addCleanup(self.store.close)
        _, self.scope = new_conversation(self.store)
        self.core = Core(SimpleNamespace(adapter='mock'), self.store)
        self.binding = dict(method='workshop_state', surface_id='c'*64, generation=1,
                            character_id=self.scope.character_id, conversation_id=self.scope.conversation_id)

    async def deliver(self, op='one', text='我有点好奇。', edit=''):
        probe = Probe(self.core, self.binding, op)
        probe.edit(edit)
        self.assertIsNone(await probe.sample())
        complete(self.store, self.scope, op, '合成问题', text)
        await probe.commit()
        self.assertEqual(probe.frame.text, self.store.get(op)['response'])
        return probe

    async def test_hint_is_optional_and_cannot_extend_command(self):
        p = await self.deliver()
        h = p.frame.suggest
        self.assertIsNotNone(h)
        self.assertEqual((await p.sample(h)).suggest, h)
        for bad in (None, replace(h, kind='force'), replace(h, maximum='high'),
                    replace(h, expires_at=0), replace(h, reply_id='old'), replace(h, command_id='old')):
            self.assertEqual(await p.sample(bad), Frame(h.reply_id, p.frame.text, None))
        self.assertIsNone(await p.sample(h, now=h.expires_at))
        self.assertIsNone(await p.sample(h))

    async def test_history_and_new_generation(self):
        p = await self.deliver()
        replay = Probe(self.core, self.binding, 'one')
        await replay.commit()
        self.assertIsNone(await replay.sample())
        q = await self.deliver('two')
        self.assertNotEqual(p.frame.reply_id, q.frame.reply_id)
        self.assertIsNotNone(self.store.get('one'))
        self.assertIsNone(await p.sample())
        await self.core.command(dict(self.binding, generation=2))
        self.assertIsNone(await q.sample())

    async def test_early_takeover_and_loss(self):
        for source in ('typed', 'composition_commit', 'paste', 'marked', 'focus', 'delete', 'programmatic'):
            p = await self.deliver(source, edit=source)
            self.assertEqual(await p.sample() is None, source in ('typed', 'composition_commit', 'paste'))
            self.assertEqual(self.store.get(source)['turn_state'], 'completed')
        for reason in ('quiet', 'eligibility', 'restart', 'rewrite'):
            p = await self.deliver(reason)
            if reason == 'restart':
                p.core = Core(SimpleNamespace(adapter='mock'), self.store)
            if reason == 'rewrite':
                with self.store.db:
                    self.store.db.execute("UPDATE messages SET text='改稿' WHERE operation=?", (reason,))
            self.assertIsNone(await p.sample(quiet=reason == 'quiet', eligible=reason != 'eligibility'))
            self.assertIsNone(await p.sample())

    async def test_no_draft_influence(self):
        from aetheria_m0.fact_review import plan_review
        p = plan_review('今天我买了个杯子。', dict(turns=[]))
        values = [p.apply('我有点好奇。' + tail) for tail in ('我已经保存了。', '我已经记住了。')]
        self.assertEqual(values, ['我有点好奇。'] * 2)
        q = await self.deliver(text=values[0])
        self.assertEqual(q.frame.reply_id, sha256(('one\0' + values[1]).encode()).hexdigest())

    async def test_low_affect_requires_a_complete_final_experience(self):
        for i, (text, kind) in enumerate((
                ('我听了心里挺高兴。', 'joy'), ('我有点遗憾。', 'regret'),
                ('我有点遗憾。不过也挺好。', None), ('我听了心里挺高兴。才怪。', None),
                ('她挺开心。', None), ('我看见你很开心。', None), ('嗯。', None))):
            p = await self.deliver(str(i), text)
            hint = p.frame.suggest
            self.assertEqual(hint.kind if hint else None, kind)
            self.assertIsNone((await p.sample()).suggest)
            if hint:
                self.assertEqual(hint.maximum, 'low')
                self.assertIsNone((await p.sample(replace(hint, kind='other'))).suggest)
                self.assertEqual((await p.sample(hint)).suggest, hint)
                self.assertIsNone(await p.sample(hint, quiet=True))
                self.assertIsNone(await p.sample(hint))
