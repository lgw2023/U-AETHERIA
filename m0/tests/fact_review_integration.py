"""Exercise streaming and proof replay through an isolated live worker and local SSE."""
import argparse
import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import signal
import threading
import time
import uuid

from aetheria_m0.__main__ import request
from aetheria_m0.identity import Scope
from aetheria_m0.live import COMBINED_CATEGORIES
from m0.tests.cognitive_integration import read_text_terminal
from m0.tests.context_reset_integration import reset
from m0.tests.identity_integration import create, history, send, state, seeing_delta
from m0.tests.integration import ready, gone
from m0.tests.live_integration import configure, host
from m0.tests.provider import provider


async def exercise(root, dsh, endpoint, *, reactions=False):
    cfg = configure(root, endpoint, calls=20, categories=COMBINED_CATEGORIES)
    endpoint.key = uuid.uuid4().hex
    env = dict(os.environ, **{cfg["credential_ref"]: endpoint.key})
    with host(root, dsh, env) as proc:
        initial = await ready(root)
        _, scope = await create(root, '独立合成样例')
        owner = (await request(root, 'owner'))['owner_id']
        # The supervisor allows three recoveries per host. Give the new
        # interrupted conversation its own profile and restart budget.
        ops = ('reaction', 'feedback', 'duration', 'feedback_cold',
               'voice_cold', 'voice_full', 'voice_after') if reactions else (
            'ordinary', 'review', 'preserve', 'cancel', 'cold',
            'share', 'curious', 'admit', 'open', 'polar', 'invite', 'relative',
            'restart', 'wording', 'wording_cold', 'reset')
        for op in ops:
            ordinary = op == 'ordinary'
            q = '陪我聊会儿。' if ordinary else '她说“明早检查”。她已经检查过了吗？'
            draft = '当然可以。' if ordinary else '她还没检查。明早再检查。'
            if op == 'preserve':
                draft = '光凭这句话还不知道。'
            if op in ('share', 'curious', 'admit', 'open', 'restart', 'reset'):
                q = '这次我又去了那个展厅。'
                draft = '上回你没去，这回推门了。后来呢？'
                if op == 'curious':
                    draft = '我有点好奇，里面怎么样？'
                elif op == 'open':
                    q = '我这次进去了。'
                    draft = '上次没进。里面怎么样，最先看到什么？'
                elif op == 'admit':
                    q = '我有点开心，也挺失落的。'
                    draft = '开心和失落可以同时在。你肯定舍不得。'
            if op == 'polar':
                q = '我刚才又走到桥边了。'
                draft = '你上次来时也这么开心吗？你累不累？'
            elif op == 'invite':
                q = '这次我只翻了第二页。你有什么想问我的？'
                draft = '第二页上是什么？让你停在那里了。'
            elif op == 'relative':
                q = '今天我又去了一趟音乐厅。'
                draft = '这次感觉怎么样？跟你上次听到的一样吗？'
            elif op in ('wording', 'wording_cold'):
                q = '你上一句说我推门了？'
                draft = '我说的是“你推门了”。'
            if op == 'reaction':
                q = '今天我改好了。'
                draft = '我觉得像打了个结。你一定很高兴。'
            elif op == 'feedback':
                q = '我挺喜欢你说的“打了个结”。'
                draft = '你肯定累坏了。“打了个结”这个说法你喜欢就好——你就是为了这个。'
            elif op == 'feedback_cold':
                q = '我喜欢你说的“你一定很高兴”。'
                draft = '“你一定很高兴”你喜欢就好。'
            elif op == 'duration':
                q = '中间两天我没碰。我很喜欢你说的“打了个结”。'
                draft = '你实际干活就一天。另外两天在休息——我记下了。你喜欢这个比喻就好。'
            if op in ('voice_cold', 'voice_full', 'voice_after'):
                q = {'voice_cold': '我挺喜欢“远行”。', 'voice_full': '我也喜欢“山风”。',
                     'voice_after': '我喜欢“月亮”。'}[op]
                draft = json.dumps(dict(voice='我有点开心。',
                                        continuation='你一定很兴奋。' if op == 'voice_cold' else ''))
            gate, started = threading.Event(), threading.Event()

            def fragments():
                yield draft[:5]
                started.set()
                assert gate.wait(20)
                yield draft[5:]

            endpoint.streams[q] = fragments
            count = len(endpoint.requests)
            # Cancellation can finish before the worker has retired and
            # become ready for a new request. Do not retry a submission.
            if op == 'cold':
                await ready(root)
            await send(root, scope, op, q)
            assert await asyncio.to_thread(started.wait, 20)
            system = endpoint.requests[-1]['system']
            if op in ('wording', 'feedback', 'curious'):
                # Includes a cold recovery and a live commit. A review
                # receipt cannot carry discarded words into instructions.
                assert '系统缩短了' in system and '推门' not in system and '你一定很高兴' not in system
            elif op == 'review':
                assert '照原样发出' in system
            elif op in ('ordinary', 'cold', 'reaction'):
                assert '照原样发出' not in system and '系统缩短了' not in system
            t0 = time.monotonic()
            old = await request(root, 'get', operation=op, **scope)
            try:
                if ordinary:
                    await seeing_delta(root, scope, op)
                await asyncio.sleep(.25)
                events = await request(root, 'events', operation=op, after=0, **scope)
                prefix = await request(root, 'stream_prefix', operation=op, turn_id=old['turn_id'], **scope)
                assert bool(events['deltas']) == ordinary and bool(prefix['prefix']) == ordinary
                assert old['response'] is None
                if op == 'cancel':
                    assert (await request(root, 'cancel', operation=op, **scope))['accepted']
                elif op == 'reset':
                    await reset(root, Scope(owner, **scope), 'clear-context')
                elif op in ('cold', 'restart', 'wording_cold', 'feedback_cold', 'voice_cold'):
                    pid = (await request(root, 'status'))['core_pid']
                    os.kill(pid, signal.SIGSTOP)
                    try:
                        gate.set()
                        await read_text_terminal(root, old)
                        os.kill(pid, signal.SIGKILL)
                        await ready(root, lambda r: r['core_pid'] != pid)
                    finally:
                        with suppress(ProcessLookupError):
                            os.kill(pid, signal.SIGCONT)
            finally:
                gate.set()
            expect = 'cancelled' if op in ('reset', 'cancel') else 'completed'
            row = await state(root, scope, op, expect)
            entries = [r for r in await history(root, scope) if r['operation'] == op and r['kind'] == 'assistant']
            if expect == 'completed':
                original = (await read_text_terminal(root, row))['messages'][0]
                assert original['text'] == draft
                assert [e['content'] for e in entries] == [row['response']]
                if op in ('share', 'restart', 'admit', 'open', 'polar', 'invite', 'relative'):
                    answers = {'admit': '开心和失落可以同时在。', 'open': '里面怎么样？',
                               'polar': '你累不累？', 'invite': '第二页上是什么？',
                               'relative': '这次感觉怎么样？'}
                    assert row['response'] == answers.get(op, '后来呢？')
                    assert entries[0]['native_id'].startswith('review-')
                elif op in ('wording', 'wording_cold'):
                    sent = endpoint.requests[-1]['messages'][0]['content'][0]['text']
                    archive = json.loads(sent.split('AETHERIA_HISTORY_V1 ', 1)[1])
                    last = archive['turns'][-1]['entries'][-1]
                    assert last['role'] == 'assistant' and '推门' not in last['text']
                    assert '推门' not in row['response'] and entries[0]['native_id'].startswith('review-')
                    if op == 'wording':
                        assert last['text'] == '后来呢？' and last['text'] in row['response']
                elif op.startswith('voice_'):
                    assert row['response'] == '我有点开心。'
                    marker = 'review-short-' if op == 'voice_cold' else 'review-intact-'
                    assert entries[0]['native_id'].startswith(marker)
                    if op != 'voice_cold':
                        expected = '系统缩短了' if op == 'voice_full' else '照原样发出'
                        assert expected in system
                        sent = endpoint.requests[-1]['messages'][0]['content'][0]['text']
                        assert '一定很兴奋' not in sent and 'continuation' not in sent
                elif op in ('reaction', 'feedback', 'feedback_cold', 'duration'):
                    assert row['response'] == {
                        'reaction': '我觉得像打了个结。', 'feedback': '“打了个结”这个说法你喜欢就好。',
                        'feedback_cold': '嗯。', 'duration': '你喜欢这个比喻就好。',
                    }[op]
                    assert entries[0]['native_id'].startswith('review-')
                    context = endpoint.requests[-1]['messages'][0]['content'][0]['text']
                    visible = [e['text'] for t in json.loads(context.split('AETHERIA_HISTORY_V1 ', 1)[1])['turns']
                               for e in t['entries'] if e['role'] == 'assistant']
                    assert all('你一定很高兴' not in a and '你就是为了这个' not in a
                               and '实际干活' not in a and '记下了' not in a for a in visible)
                elif op in ('cold', 'review'):
                    assert draft != row['response'] and '明早检查' in row['response']
                    assert entries[0]['native_id'].startswith('review-')
                else:
                    assert row['response'] == draft
                assert (await send(root, scope, op, q))['response'] == row['response']
                if op in ('preserve', 'curious'):
                    context = endpoint.requests[-1]['messages'][0]['content'][0]['text']
                    archive = json.loads(context.split('AETHERIA_HISTORY_V1 ', 1)[1])
                    prior = [e['text'] for t in archive['turns'] for e in t['entries'] if e['role'] == 'assistant']
                    assert prior and all('她还没检查' not in a and '推门' not in a for a in prior)
                    if op == 'curious':
                        assert '后来呢？' in prior
            else:
                assert not entries and row['response'] is None
            assert len(endpoint.requests) == count + 1
            if not ordinary:
                assert not (await request(root, 'events', operation=op, after=0, **scope))['deltas']
            print(json.dumps(dict(op=op, state=expect, prefix=bool(prefix['prefix']), chunks=len(events['deltas']),
                                  elapsed_ms=round((time.monotonic()-t0)*1000, 2),
                                  answer=row['response']), ensure_ascii=False), flush=True)
        await request(root, 'stop')
        assert proc.wait(timeout=15) == 0
    await gone(initial['host_pid'])
    await gone(initial['core_pid'])
    assert not (root/'host.sock').exists()


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('--dsh', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir()
    with provider() as ep:
        asyncio.run(exercise(args.output, args.dsh.resolve(), ep))
    isolated = args.output / 'reactions'
    isolated.mkdir()
    with provider() as ep:
        asyncio.run(exercise(isolated, args.dsh.resolve(), ep, reactions=True))
