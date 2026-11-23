import unittest

from pet.power import system_events, verify


class WakeEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.power = [("Sleep", 20000), ("Wake", 80000)]

        def row(time, kind, **fields):
            return dict(wall_ms=time, pid=7, kind=kind, **fields)

        health = dict(core_pid=2, host_pid=1, dsh_pid=3, runtime="ready")
        self.rows = [
            row(1000, "binding", generation=1, outfit="sample"),
            row(19000, "health", **health),
            row(20000, "window", event="system_sleep"),
            row(20100, "suspended", active_canvases=0),
            row(80000, "window", event="system_wake"),
            row(80200, "binding", generation=3, outfit="sample"),
            row(80300, "stage", generation=3, stage="core_receipt"),
            row(85000, "health", **health),
        ]

    def test_correlates_release_new_generation_and_scoped_core_after_wake(self):
        (result,) = verify(self.rows, self.power)
        self.assertEqual(result["recovery_ms"], 200)
        self.assertEqual(result["pids_before"], result["pids_after"])
        self.assertTrue(result["core_acknowledged"])

    def test_notification_without_a_physical_sleep_and_full_wake_is_insufficient(self):
        events = system_events(
            [
                "2026-11-23 16:10:00 +0800 Sleep  Entering Sleep state due to 'Software Sleep'",
                "2026-11-23 16:11:00 +0800 DarkWake  DarkWake from Deep Idle",
                "2026-11-23 16:11:01 +0800 Wake Requests       \tprocess=service info=WakeRequest",
            ]
        )
        self.assertEqual([kind for kind, _ in events], ["Sleep"])
        self.assertFalse(verify(self.rows, []))
        self.assertFalse(verify(self.rows, [("Sleep", 20000)]))

    def test_powerd_full_wake(self):
        events = system_events(
            [
                "2026-11-23 16:11:00 +0800 Wake                \tWake from Deep Idle [CDNVA]"
            ]
        )
        self.assertEqual([kind for kind, _ in events], ["Wake"])

    def test_other_process_or_later_cycle_cannot_supply_missing_evidence(self):
        for i in (1, 3, 5, 6, 7):
            with self.subTest(i=i):
                rows = [dict(r) for r in self.rows]
                rows[i]["pid"] += 1
                self.assertFalse(verify(rows, self.power))
        rows = list(self.rows)
        rows.insert(5, dict(rows[2], wall_ms=80100))
        self.assertFalse(verify(rows, self.power))

    def test_old_generation_wrong_binding_or_stale_core_is_rejected(self):
        for i, change in [
            (5, {"generation": 1}),
            (5, {"outfit": "other"}),
            (7, {"runtime": "offline"}),
        ]:
            with self.subTest(change=change):
                rows = [dict(r) for r in self.rows]
                rows[i].update(change)
                self.assertFalse(verify(rows, self.power))
