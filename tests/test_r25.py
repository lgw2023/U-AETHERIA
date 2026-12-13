import unittest
from math import isclose
import numpy as np
from adapters.loco.r25_idle import Companion, apply
from adapters.loco.r25_art import arc, wrist, s


class Response(unittest.TestCase):
    def test_hand_crown(self):
        for q in np.linspace(45, 90, 181):
            for rows in arc(q, q)[2]:
                s.Surface(rows)
            x = np.array([291.0, 305.0, 319.0, 332.0])
            y = np.array([369.5, 360, 351.5, 345.5])
            a, b = wrist(x, y, q / 90)
            np.testing.assert_equal(x, a)
            np.testing.assert_equal(y, b)

    def test_one_nod(self):
        m = Companion()
        neutral = m.pose()
        self.assertEqual(m.request(1, 1, 2, True), "stale")
        self.assertEqual(m.request(2, 1, 2, False), "busy")
        self.assertEqual(m.request(2, 2, 2, True), "accepted")
        m.advance(0.4)
        self.assertEqual(m.request(2, 3, 2, True), "duplicate")
        self.assertEqual(m.pose()["nod"], 1)
        self.assertTrue(m.advance(0.65))
        self.assertEqual(neutral, m.pose())
        self.assertEqual(m.request(2, 2, 2, True), "stale")
        m.cancel(True)
        self.assertFalse(m.advance(8))
        self.assertEqual(neutral, m.pose())
        with self.assertRaises(ValueError):
            m.advance(-0.01)

    def test_idle_root_and_contact(self):
        m = Companion()
        frames = []
        for i in range(840):
            v = m.pose()
            frames.append(v)
            base = np.array([[220.0, 440.0], [228.0, 552.0], [260.0, 672.0]])
            layers = [
                dict(id=k, base=dict(xy=base))
                for k in ("leg.L", "boot.R", "torso", "head")
            ]
            apply(dict(shift=np.zeros(2), layers=layers), v)
            for layer in layers[:2]:
                np.testing.assert_array_equal(layer["base"]["xy"], base)
            self.assertTrue(isclose(layers[2]["base"]["xy"][1, 1], 552))
            m.advance(1 / 60)
        self.assertEqual(max(v["blink"] for v in frames), 1)
        self.assertGreater(max(v["breath"] for v in frames), 0.99)
        self.assertLessEqual(max(abs(v["tilt"]) for v in frames), 0.006)
