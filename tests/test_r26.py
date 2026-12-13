"""Private Studio artwork is not required to check lease and joint invariants."""

import unittest
import numpy as np

from adapters.loco.r26_motion import Motion, sample
from adapters.loco.r26_art import shaft, wrist
from adapters.webgl2.r26_arm import pose, strip_triangles, areas, closed, aperture


class Context(unittest.TestCase):
    def test_restricted_bezier(self):
        curve = [0, 0, 0, 0.1, 0, 1, 0.2, 0, 0.3, 1, 0.4, 1, 0, 0.5, 1]
        self.assertAlmostEqual(sample(curve, 0.25), 0.5)
        self.assertEqual(sample(curve, 0.02), 0)
        self.assertEqual(sample(curve, 1), 1)

    def test_clock(self):
        m = Motion({})
        for name, limit in [
            ("WaveL", 3.06),
            ("ListenEnter", 4.92),
            ("acknowledge", 1.04),
        ]:
            n = m.latest + 1
            self.assertEqual(m.request_clip(name, 2, n, 3, True), "stale")
            self.assertEqual(m.request_clip(name, 3, n, 3, True), "accepted")
            self.assertEqual(m.request_clip(name, 3, n + 1, 3, True), "duplicate")
            self.assertFalse(m.advance(limit - 0.01))
            self.assertTrue(m.advance(0.011))
            self.assertEqual(m.label(), "Idle")
            self.assertEqual(m.pose(), Motion({}).pose())
        self.assertEqual(m.request_clip("ListenExit", 3, 100, 3, True), "busy")
        self.assertEqual(m.request_clip("ListenEnter", 3, 101, 3, True), "accepted")
        m.advance(0.6)
        self.assertEqual(m.request_clip("ListenExit", 4, 102, 4, True), "exiting")
        self.assertEqual(m.label(), "ListenEnter")
        m.advance(0.83)
        self.assertEqual(m.label(), "ListenExit")
        self.assertTrue(m.advance(1.10))
        m.cancel(True)
        self.assertFalse(m.advance(100))

    def test_wrist_and_footprint(self):
        x = np.array([291, 305, 319, 332])
        y = np.array([369.5, 360, 351.5, 345.5])
        for u in np.linspace(0, 1, 181):
            a, b = wrist(x, y, u)
            np.testing.assert_equal(a, x)
            np.testing.assert_equal(b, y)
            bend = 4 * u * (1 - u)
            width, axis = shaft(1 - 0.74 * bend**2, x, y, [0.0, 400.0], bend)
            self.assertGreaterEqual(width, 0.522)
            self.assertTrue(np.isfinite(axis).all())

    def test_palm_projects_about_fixed_pivot(self):
        wrist = np.array([[755.0, 1047.0]])
        np.testing.assert_equal(closed(wrist), wrist)
        uv = np.stack(
            np.meshgrid(np.linspace(80, 277, 10), np.linspace(158, 337, 15)), -1
        ).reshape(-1, 2) + [610, 810]
        for hand in np.linspace(0, 1, 121):
            u = aperture(hand)
            t = u * u * (3 - 2 * u)
            pts = closed(uv) * (1 - t) + uv * t
            self.assertGreater(
                areas(pose(pts, "hand", 1, hand), strip_triangles(15, 10)).min(), 0
            )

    def test_articulation(self):
        for key, box in [
            ("sleeve", (629, 826, 851, 1042)),
            ("cuff", (695, 993, 800, 1070)),
            ("hand", (695, 990, 867, 1117)),
        ]:
            x, y, r, b = box
            uv = np.stack(
                np.meshgrid(
                    np.linspace(x - 2, r + 2, 10), np.linspace(y - 2, b + 2, 15)
                ),
                -1,
            ).reshape(-1, 2)
            triangles = strip_triangles(15, 10)
            np.testing.assert_equal(pose(uv, key, 0, 0), uv)
            for t in np.linspace(0, 1, 61):
                for arm, hand in ((t, 0), (1, t)):
                    self.assertGreater(
                        areas(pose(uv, key, arm, hand), triangles).min(), 0
                    )
