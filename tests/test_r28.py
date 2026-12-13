import unittest
from adapters.loco.r28_speech import Speech, KEYS, key_at


class TestSpeech(unittest.TestCase):
    def setUp(self):
        self.m = Speech({})
        self.ticket = 0

    def send(self, name):
        self.ticket += 1
        return self.m.request_clip(name, 1, self.ticket, 1, True)

    def test_speech_lease(self):
        m = self.m
        self.assertEqual(self.send("Smile"), "accepted")
        m.advance(0.4)
        smile = m.pose()["face"]
        self.assertEqual(self.send("Speech"), "accepted")
        self.assertEqual(self.send("Speech"), "duplicate")
        self.assertEqual(self.send("Sequence"), "duplicate")
        p = dict(generation=1, serial=m.serial, open=0.66, form=0, time=0.32)
        self.assertEqual(m.receive(p, 2), "stale")
        self.assertEqual(m.receive(p, 1), "sampled")
        self.assertEqual(m.receive(dict(p, time=0.2), 1), "invalid")
        self.assertEqual(m.receive(dict(p, open=1.1), 1), "invalid")
        m.advance(1.84)
        self.assertEqual(m.pose()["blink"], 1)
        self.assertEqual(m.pose()["mouth"], [0.66, 0.84])
        self.assertEqual(self.send("EndSpeech"), "interrupted")
        self.assertEqual(m.pose()["face"], smile)
        self.assertNotIn("mouth", m.pose())
        self.send("Speech")
        self.assertEqual(m.receive(dict(p, done=True), 1), "stale")
        self.assertEqual(self.send("Neutral"), "accepted")
        m.advance(0.4)
        self.assertFalse(any(m.pose()["face"]))
        self.assertEqual(m.receive(dict(p, serial=m.serial, done=True), 1), "sampled")
        self.assertTrue(m.advance(0.1))
        self.assertFalse(any(m.pose()["face"]))
        self.assertIsNone(m.start)
        self.assertEqual(m.receive(p, 1), "stale")

    def test_keys(self):
        for t, a, f in KEYS:
            self.assertEqual(key_at(t), (a, f))
        self.send("Timeline")
        self.m.advance(2.45)
        self.assertEqual(self.m.pose()["mouth"], [0.81, -1])
        self.assertTrue(self.m.advance(2.21))
        self.assertIsNone(self.m.clip)

    def test_cancel(self):
        self.send("Interrupt")
        self.m.advance(0.4)
        self.m.cancel(True)
        self.assertFalse(self.m.enabled)
        self.assertIsNone(self.m.plan)
        self.assertIsNone(self.m.cue)
