from unittest import TestCase
from unittest.mock import patch
from aetheria_m0.offline_media import OfflineMedia


class Lease(TestCase):
    def test_scope_and_single_use(self):
        h = OfflineMedia()
        b = dict(surface_id="x", generation=1, outfit_scope={"ticket": "t"})
        s = dict(state="active", character_state="active", context_generation=1,
                 basis_revision=["epoch", 0, 1], version=1)
        i = dict(operation="op", generation=1, turn_id="t", character_id="a",
                 conversation_id="c", core_epoch="epoch", expires_at=1e15)
        t = dict(id="op", turn_id="t", turn_state="completed", response="你好，今天过得怎么样？")
        self.assertIsNone(h.decide(b, s, i, t, "acquire"))
        h.submitted("op")
        self.assertIsNone(h.decide(b, s, i, dict(t, turn_state="running"), "acquire"))
        g = h.decide(b, s, i, t, "acquire")
        self.assertIsNone(h.decide(b, s, i, t, "acquire"))
        request = dict(id=g["id"], phase="playing")
        for row, fields in [(b, ("surface_id", "generation", "outfit_scope")),
                            (i, ("core_epoch", "character_id", "conversation_id", "turn_id")),
                            (s, ("version", "context_generation"))]:
            for key in fields:
                with self.subTest(key=key), patch.dict(row, {key: "old"}):
                    self.assertIsNone(h.decide(b, s, i, t, request))
        for key in g["id"]:
            self.assertIsNone(h.decide(b, s, i, t, dict(request, id={**g["id"], key:"bad"})))
        self.assertTrue(h.decide(b, s, i, t, dict(request, phase="paused")))
        with patch("aetheria_m0.offline_media.monotonic_ns", return_value=h.until):
            self.assertIsNone(h.decide(b, s, i, t, request))
        self.assertIsNone(h.decide(b, s, i, t, "acquire"))


from unittest import IsolatedAsyncioTestCase
from aetheria_m0.local_speech import Job, validate


class Generation(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.media = OfflineMedia()
        self.media.writer = "/usr/bin/false"
        self.media.submitted("request")
        self.media.committed("request")
        self.base = dict(surface_id="a", generation=2, outfit_scope={"ticket": "ok"})
        self.status = dict(state="active", character_state="active", context_generation=1,
                           basis_revision=["epoch", 0, 1], version=1)
        self.item = dict(operation="request", generation=2, turn_id="t", character_id="a",
                         conversation_id="c", core_epoch="epoch", expires_at=1e15)
        self.turn = dict(id="request", turn_id="t", turn_state="completed", response="新的一天。")

    def poll(self, request="acquire"):
        return self.media.decide(self.base, self.status, self.item, self.turn, request)

    async def asyncTearDown(self):
        self.media.discard()
        if self.media.draining:
            await self.media.draining

    async def test_no_partial_duplicate_or_late(self):
        with patch.dict(self.turn, turn_state="running"):
            self.assertIsNone(self.poll())
        job = self.poll()["synthesis"]["job"]
        self.assertIsNone(self.poll())
        self.media.retire("a", 2)
        self.assertIsNone(self.poll(dict(job=job, phase="generate", offset=0)))
        self.assertIsNone(self.poll())

    async def test_bad_pcm(self):
        for raw in (b"", b"junk"*4000, (22050).to_bytes(4,"little")+bytes(8192)):
            with self.assertRaises(ValueError):
                validate(raw)

    async def test_writer_failure(self):
        key = self.poll()["synthesis"]["job"]
        await self.media.job.task
        r = self.poll(dict(job=key, offset=0, phase="generate"))
        self.assertTrue(r["synthesis"]["error"])
        self.assertIsNone(self.poll())

    async def test_changed_scope_cancel_and_digest_race(self):
        for event in ("bad", "cancel", "context", "reply", "expiry", "replace", "good"):
            with self.subTest(event=event):
                self.media.submitted("request")
                self.media.committed("request")
                with patch.object(Job, "render", return_value=None):
                    key = self.poll()["synthesis"]["job"]
                    job = self.media.job
                    await job.task
                job.data, job.digest = b"done", "digest"
                self.poll(dict(job=key, phase="generate", offset=0))
                req = dict(job=key, phase="generate", offset=4, sha256="digest")
                if event == "bad":
                    req["sha256"] = "bad"
                if event == "cancel":
                    req["phase"] = "interrupted"
                if event == "expiry":
                    self.media.until = 0
                if event == "context":
                    self.status["context_generation"] += 1
                if event == "reply":
                    self.turn["response"] += "好"
                if event == "replace":
                    self.media.submitted("other")
                grant = self.poll(req)
                if event == "good":
                    self.assertEqual(grant["id"]["file"], key)
                    self.assertIsNone(self.poll(req))
                else:
                    self.assertIsNone(grant)
