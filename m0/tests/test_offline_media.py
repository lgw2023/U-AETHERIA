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
