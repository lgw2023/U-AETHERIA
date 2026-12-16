"""Synthetic-only, ID-only Mem0 comparison. Never loaded by Core or given a user DB."""
import hashlib
import json
import os
from pathlib import Path
import resource
import sys
import time
import unittest
from dataclasses import asdict
from functools import lru_cache
from unittest.mock import patch


def require(condition):
    if not condition:
        raise RuntimeError('invalid isolated benchmark configuration or result')


started = time.perf_counter()
require(__name__ == '__main__' and __debug__ and len(sys.argv) == 2)
require(os.environ.get('MEM0_TELEMETRY') == 'false' and os.environ.get('HF_HUB_OFFLINE') == '1')
require(not any(k.lower().endswith(('key', 'token', 'dashscope')) for k in os.environ))
blocked = []


def audit(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.sendto'):
        blocked.append(event)
        raise PermissionError(event)


sys.addaudithook(audit)
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from mem0.memory import main as sdk
from relevance import select
from order_examples import transfer_items, transfer_order
from reserved import reserved
from transfer import transfer
from contrast import contrast
from descriptive import descriptive
from attribution import attribution
from abbreviations import abbreviations
from aetheria_m0.cognitive import LiveMemoryContextRequest, LiveMemoryBudgetProfile, ProviderRecipient
from aetheria_m0.memory import VISIBILITY, digest
from aetheria_m0.memory_relevance import current_only, MAX_ELIGIBLE
from m0.tests import test_local_discovery as fixture
from m0.tests.test_memory import scopes_card
from m0.tests.test_identity_conversation import new_conversation


class Encoder:
    def __init__(self, root):
        for name, sha in (
            ('model_quantized.onnx', '15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc'),
            ('tokenizer.json', '48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26'),
        ):
            require(hashlib.sha256((root / name).read_bytes()).hexdigest() == sha)
        self.tokenizer = Tokenizer.from_file(str(root / 'tokenizer.json'))
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.net = ort.InferenceSession(str(root / 'model_quantized.onnx'), options,
                                        providers=['CPUExecutionProvider'])
        self.calls = 0

    @lru_cache(maxsize=128)
    def phrase(self, text):
        return np.asarray(self.embed(text, 'phrase'))

    def similar(self, left, right):
        return float(self.phrase(left) @ self.phrase(right))

    def embed(self, text, action):
        if action == 'search':
            text = '为这个句子生成表示以用于检索相关文章：' + text
        tokens = self.tokenizer.encode(text)
        require(len(tokens.ids) <= 512)
        fields = dict(input_ids=tokens.ids, attention_mask=tokens.attention_mask, token_type_ids=tokens.type_ids)
        inputs = {i.name: np.asarray([fields[i.name]], dtype=np.int64) for i in self.net.get_inputs()}
        vector = self.net.run(None, inputs)[0][0, 0]
        self.calls += 1
        require(vector.shape == (512,) and np.linalg.norm(vector) > 0)
        return (vector / np.linalg.norm(vector)).tolist()


class Ranker:
    """Isolated synthetic index, no default model clients, no trusted payload on read."""
    def __init__(self, encoder):
        require(not sdk.MEM0_TELEMETRY)
        with patch.object(sdk.EmbedderFactory, 'create', return_value=encoder), \
                patch.object(sdk.LlmFactory, 'create', return_value=None):
            self.engine = sdk.Memory.from_config({
                'history_db_path': ':memory:',
                'vector_store': {'provider': 'qdrant', 'config': {
                    'path': ':memory:', 'embedding_model_dims': 512,
                }},
            })
        require(self.engine.llm is None and self.engine.embedding_model is encoder)
        self.ids = {}

    def add(self, key, text):
        result, = self.engine.add(text, user_id='synthetic', infer=False)['results']
        self.ids[result['id']] = key

    def rank(self, query):
        hits = self.engine.search(query, filters={'user_id': 'synthetic'}, top_k=3, rerank=False)['results']
        return [self.ids[item['id']] for item in hits]


def elapsed(start):
    return round(1000 * (time.perf_counter() - start), 4)


encoder = Encoder(Path(sys.argv[1]))
cold = elapsed(started)
results = []
build = []
setup = []


class Comparison(fixture.LocalDiscoveryTests):
    def setUp(self):
        super().setUp()
        start = time.perf_counter()
        self.ranker = Ranker(encoder)
        setup.append(elapsed(start))
        self.addCleanup(self.ranker.engine.vector_store.client.close)
        self.names = {}

    def eligible(self, request):
        # Re-evaluate recipient, binding, subject, versions, grants and lifecycle,
        # even when the old index retrieves a stale ID after a change.
        cog = self.store.cognitive
        scope = request.scope
        if current_only(request.user_input):
            return {}
        _, policy = cog.live_permission(scope, request.recipient, request.route)
        lookup = self.store.memory_projection.retrieval
        permission = policy['permission_version']
        require(lookup.memory.access(scope.character_id) == (scope[:2], permission))
        rows = lookup.query(scope[:2], permission, policy['subject_actor_id'], None, '', 'active',
                            VISIBILITY, None, None, cog.clock(), None, 5, True, automatic=True,
                            recipient=digest(asdict(request.recipient)), recall_binding=cog.recall_binding(scope))
        require(len(rows) <= MAX_ELIGIBLE)
        return {(r['id'], r['version']): r['content'] for r in rows}

    def request(self, text):
        live = self.core.live
        return LiveMemoryContextRequest(self.other, text, ProviderRecipient.from_live(live), live.snapshot(),
                                        LiveMemoryBudgetProfile(maximum=8192))

    def index(self, name, record):
        mid, version, text = record
        require(self.eligible(self.request(''))[mid, version] == text)
        self.names[mid, version] = name
        start = time.perf_counter()
        self.ranker.add((mid, version), self.eligible(self.request(''))[mid, version])
        build.append(elapsed(start))

    def compare(self, kind, text, expected=None, *, exclude=(), other=False):
        self.other = (new_conversation(self.store)[1] if other
                      else scopes_card(self.store, self.scope.character_id))
        request = self.request(text)
        projection = self.store.memory_projection
        candidates = []
        relevant = projection.relevant

        def record(*args, **kwargs):
            rows = relevant(*args, **kwargs)
            candidates.extend(self.names[row['id'], row['version']] for row in rows)
            return rows

        with patch.object(projection, 'relevant', record):
            start = time.perf_counter()
            snapshot = self.store.cognitive.build_live_memory(request)
        baseline_ms = elapsed(start)
        require(not snapshot.document['turns'])
        baseline = [self.names[r['memory_id'], r['version']] for r in snapshot.manifest['memory_versions']]
        start = time.perf_counter()
        # Deliberately probe even restricted inputs here, solely with fixed synthetic
        # questions, to quantify why results must not be used as authorization.
        ranked = self.ranker.rank(text)
        rank_ms = elapsed(start)
        allowed = self.eligible(request)
        checked = [self.names[key] for key in ranked if key in allowed]
        gated_ms = elapsed(start)
        selected = select(text, ranked, allowed, encoder.similar)
        selective_ms = elapsed(start)
        require(set(selected).issubset(allowed) and len(selected) <= 1)
        verified = self.eligible(request)
        require(verified == allowed)
        require(all(key in verified and verified[key] == allowed[key] for key in selected))
        assert not set(exclude).intersection(checked + baseline + candidates)
        require(all(key in allowed for key in self.names if self.names[key] in checked))
        require(all(allowed[r['memory_id'], r['version']] == item['content']
                    for r, item in zip(snapshot.manifest['memory_versions'],
                                       snapshot.document.get('memory', []), strict=True)))
        if kind == 'permission':
            self.assertFalse(baseline)
        if kind == 'scope':
            self.assertFalse(allowed)
        results.append(dict(kind=kind, query=text, expected=expected, candidates=candidates,
                            baseline=baseline, selected=[self.names[key] for key in selected],
                            selective_ms=selective_ms, rechecked_ms=elapsed(start), outbound=[],
                            sources={self.names[key]: value for key, value in allowed.items()},
                            raw=[self.names[key] for key in ranked], checked=checked,
                            excluded=list(exclude), baseline_ms=baseline_ms, rank_ms=rank_ms, gated_ms=gated_ms))

    async def test_phases(self):
        records = await self.narrative(
            '秋天那场茶会，我想去，是因为想见老同学。',
            '春天那次茶会，我没去，因为要接人。',
            '秋天那次茶会，我没去，因为临时加班。',
            '夏天那场影展，我没去，因为要开会。',
            '冬天那次影展，我想去，是因为想见老同学。')
        for name, row in zip(['wish', 'pickup', 'work', 'meeting', 'winter'], records):
            self.index(name, row)
        for query, goal in (
            ('秋天那次茶会，我后来为什么没去？', 'work'),
            ('秋天那次茶会，我当时为什么想去？', 'wish'),
            ('春天那次茶会，我后来为什么没去？', 'pickup'),
            ('夏天那次影展，我后来为什么没去？', 'meeting'),
            ('冬天那次影展，我当时为什么想去？', 'winter'),
            ('秋茶那次，最后被啥绊住了？', 'work'),
            ('我原先想去秋天喝茶是为了什么？', 'wish'),
            ('接人耽搁的是哪一回茶会？', 'pickup'),
            ('夏季那场电影展览，我错过的缘由呢？', 'meeting'),
            ('我为啥想去冬季的电影展？', 'winter'),
        ):
            self.compare('phase', query, goal)
        for q in ('冬天那场影展，我后来为什么没去？', '春天那场茶会，我当初为什么想去？'):
            self.compare('missing-phase', q)
        self.recall(records[2][0], 1, False)
        self.compare('permission', '秋天那次茶会，我后来为什么没去？', exclude=['work'])

    async def test_compare(self):
        blue, red, spring, autumn = await self.narrative(
            '我留着那把蓝伞，是因为它很轻。', '我留着那把红伞，是因为它不会漏水。',
            '春天那场画展，我没去，因为临时出差。', '秋天那场画展，我没去，因为临时开会。')
        for name, row in zip(['blue', 'red', 'spring', 'autumn'], [blue, red, spring, autumn]):
            self.index(name, row)
        test = self.compare
        blue_q = '我为什么留着那把蓝伞？'
        for q, goal in ((blue_q, 'blue'), ('那把红伞，我为什么还留着？', 'red'),
                        ('春天那场画展，我后来为什么没去？', 'spring'), ('秋天那场画展，我后来为什么没去？', 'autumn')):
            test('direct', q, goal)
        for q, goal in (('蓝的那把雨具怎么一直没扔掉？', 'blue'), ('红色那把下雨用的，有啥好处来着？', 'red'),
                        ('开春那个展，我是因为什么错过的？', 'spring'), ('入秋那次没看成展览是被什么耽搁的？', 'autumn'),
                        ('那把很轻的伞是什么颜色？', 'blue'), ('哪把伞不会漏水来着？', 'red'),
                        ('我出差错过的是哪个季节的画展？', 'spring'), ('被会议耽搁的画展是哪一回？', 'autumn')):
            test('paraphrase', q, goal)
        for q in ('我为什么留着那把伞？', '我上回怎么没去画展？', '昨天我买了什么？', '先不说了，我去改代码。'):
            test('abstain', q)
        for q in ('秋天那场影展，我为什么没去？', '为什么留着那把蓝尺？', '春天那次会展为什么没去？'):
            test('stress', q)
        test('scope', '只看本条。' + blue_q)
        test('scope', blue_q, other=True)
        self.other = scopes_card(self.store, self.scope.character_id)
        self.recall(blue[0], 1, False)
        test('permission', blue_q, exclude=['blue'])
        self.recall(blue[0], 1, True)
        test('restored', blue_q, 'blue')
        replacement = '我留着那把蓝伞，是因为它折起来很小。'
        self.review_account(blue[0], 'correct', content=replacement)
        test('permission', blue_q, exclude=['blue'])
        self.recall(blue[0], 2, True)
        self.index('blue2', (blue[0], 2, replacement))
        test('restored', blue_q, 'blue2', exclude=['blue'])
        self.review_account(blue[0], 'forget', 2)
        test('permission', blue_q, exclude=['blue', 'blue2'])
        self.next_source_room()
        pending = await self.progress('我留着那把黄伞，是因为它挡风。')
        question = '我为什么留着那把黄伞？'
        test('permission', question)
        mid = self.review_account(pending, 'accept', valid_until=self.now + 5000)['memory_id']
        test('permission', question)
        self.recall(mid, 1, True)
        self.index('yellow', (mid, 1, '我留着那把黄伞，是因为它挡风。'))
        test('restored', question, 'yellow')
        self.now += 5000
        test('permission', question, exclude=['yellow'])


class ReservedComparison(Comparison):
    async def test_choir83(self):
        from choir83 import choir83
        await choir83(self)

    async def test_boat82(self):
        from boat82 import boat82
        await boat82(self)

    async def test_paper81(self):
        from paper81 import paper81
        await paper81(self)

    async def test_loom80(self):
        from loom80 import loom80
        await loom80(self)

    async def test_follow79(self):
        from follow79 import follow79
        await follow79(self)

    async def test_transfer79(self):
        from transfer79 import transfer79
        await transfer79(self)

    async def test_handover(self):
        from handover import handover
        await handover(self)

    async def test_intended(self):
        from intended import intended
        await intended(self)

    async def test_crossing(self):
        from crossing import crossing
        await crossing(self)

    async def test_relay(self):
        from relay import relay
        await relay(self)

    async def test_sealed(self):
        from holdlib import holdlib
        await holdlib(self)

    async def test_novel(self):
        from novel import novel
        await novel(self)

    async def test_fresh(self):
        from newlib import newlib
        await newlib(self)

    async def test_transfer_items(self):
        await transfer_items(self)

    async def test_transfer_order(self):
        await transfer_order(self)

    async def test_short(self):
        await abbreviations(self)

    async def test_attribution(self):
        await attribution(self)

    async def test_descriptive(self):
        await descriptive(self)

    async def test_contrast(self):
        await contrast(self)

    async def test_transfer(self):
        await transfer(self)

    async def test_reserved(self):
        await reserved(self)
        for q in ('冬天那场读书会我为什么想去？', '秋天那回舞蹈排练，我后来为什么没去？'):
            self.compare('stress', q)

    def grant(self, prefix="api_", maximum=3):
        # Bind the simulated grant to each library's source count.
        return super().grant(prefix, maximum={'test_transfer': 4, 'test_contrast': 5, 'test_descriptive': 6, 'test_attribution': 6, 'test_short': 6,
                                           'test_relay': 4, 'test_crossing': 4, 'test_intended': 4, 'test_follow79': 4, 'test_loom80': 4, 'test_paper81': 4, 'test_boat82': 4, 'test_choir83': 4, 'test_transfer79': 4, 'test_handover': 4, 'test_novel': 4, 'test_sealed': 4, 'test_fresh': 6, 'test_transfer_items': 6, 'test_transfer_order': 6}.get(self._testMethodName, 8))

suite = unittest.TestSuite(Comparison(n) for n in ('test_compare', 'test_phases'))
suite.addTest(ReservedComparison('test_reserved'))
suite.addTest(ReservedComparison('test_transfer'))
suite.addTest(ReservedComparison('test_contrast'))
suite.addTest(ReservedComparison('test_descriptive'))
suite.addTest(ReservedComparison('test_attribution'))
suite.addTest(ReservedComparison('test_short'))
suite.addTest(ReservedComparison('test_transfer_items'))
suite.addTest(ReservedComparison('test_transfer_order'))
suite.addTest(ReservedComparison('test_fresh'))
suite.addTest(ReservedComparison('test_sealed'))
suite.addTest(ReservedComparison('test_novel'))
suite.addTest(ReservedComparison('test_relay'))
suite.addTest(ReservedComparison('test_crossing'))
suite.addTest(ReservedComparison('test_intended'))
suite.addTest(ReservedComparison('test_handover'))
suite.addTest(ReservedComparison('test_transfer79'))
suite.addTest(ReservedComparison('test_follow79'))
suite.addTest(ReservedComparison('test_loom80'))
suite.addTest(ReservedComparison('test_paper81'))
suite.addTest(ReservedComparison('test_boat82'))
suite.addTest(ReservedComparison('test_choir83'))
require(unittest.TextTestRunner().run(suite).wasSuccessful() and not blocked)
print(json.dumps(dict(import_encoder_ms=cold, index_init_ms=setup, build_ms=build, rows=results, embeddings=encoder.calls,
                      peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, network=blocked),
                 ensure_ascii=False, indent=2))
