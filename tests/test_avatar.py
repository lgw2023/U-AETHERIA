from unittest import TestCase

from studio.avatar import encode, decode, DEFAULT_INPUT


class AvatarArchive(TestCase):
    def setUp(self):
        rig = dict(profile=True, model={"textures": {"hat": "a"}}, link=True, left=True, right=True,
                   tracks=True, charts=True, bank={"in": [1]*43, "out": [2]*43})
        self.data = dict(adapter="c03-stage-v1", fps=30, rig=rig, interaction=DEFAULT_INPUT.copy(),
                         base="a"*64, revision="b"*64,
                         variant=dict(base="a"*64, revision="b"*64, textures={"hat": "b"}))

    def test_exact_roundtrip(self):
        blob = encode(self.data)
        self.assertEqual(self.data, decode(blob))
        self.assertEqual(blob, encode(decode(blob)))

    def test_digest_and_header(self):
        blob = encode(self.data)
        for bad in (blob[1:], blob[:-1], blob + b"x", blob.replace(b"hat", b"cap")):
            with self.assertRaises(ValueError):
                decode(bad)

    def test_identity_and_tracks(self):
        for field in ("base", "revision"):
            with self.assertRaises(ValueError):
                encode(dict(self.data, **{field: "c"*64}))
        self.data["rig"]["bank"]["in"].pop()
        with self.assertRaises(ValueError):
            encode(self.data)

    def test_invalid_interactions(self):
        for config in [dict(touch=["right"]), dict(wave=["left"]), dict(hitAlpha=0),
                       dict(hitAlpha=True), dict(resumeWalk=1)]:
            with self.assertRaises(ValueError):
                encode(dict(self.data, interaction=dict(DEFAULT_INPUT, **config)))

    def test_unsupported_layer(self):
        self.data["variant"]["textures"] = {"missing": "x"}
        with self.assertRaises(ValueError):
            encode(self.data)
