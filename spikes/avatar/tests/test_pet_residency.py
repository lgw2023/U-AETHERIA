import unittest

from pet.evidence import full_residency, residency, window_cycles


class ResidencyCyclesTest(unittest.TestCase):
    def setUp(self):
        def event(seq, kind, **fields):
            return dict(
                pid=10, seq=seq * 10, elapsed_ms=seq * 30000, kind=kind, **fields
            )

        self.rows = [
            event(1, "residency_start"),
            event(2, "stage", stage="visible_frame", generation=1),
            event(3, "control_dispatch", action="hide"),
            event(4, "suspended", active_canvases=0),
            event(5, "os_sample", shell_cpu=0.1, webkit={"web": {"cpu": 0.2}}),
            event(6, "control_dispatch", action="restore"),
            event(7, "stage", stage="visible_frame", generation=3),
            event(8, "stage", stage="core_receipt", generation=3),
            event(9, "control_dispatch", action="hide"),
            event(10, "suspended", active_canvases=0),
            event(11, "control_dispatch", action="restore"),
            event(12, "stage", stage="visible_frame", generation=5),
            event(13, "stage", stage="core_receipt", generation=5),
            event(14, "residency_end"),
        ]
        # Native order-out / order-front notifications follow each scheduled action.
        for step, name in ((3, "hide"), (6, "restored"), (9, "hide"), (11, "restored")):
            self.rows.append(
                dict(
                    pid=10,
                    seq=step * 10 + 1,
                    elapsed_ms=step * 30000 + 1,
                    kind="window",
                    event=name,
                )
            )

    def test_complete_residency_duration(self):
        self.assertTrue(full_residency(180))
        self.assertTrue(full_residency(1800))
        self.assertTrue(full_residency(2325.037))
        self.assertFalse(full_residency(179.99))
        self.assertFalse(full_residency(60))

    def test_explicit_long_run_cannot_finish_at_default_duration(self):
        with self.assertRaisesRegex(ValueError, "requested duration"):
            residency([dict(kind="residency_start", duration_s=1800),
                       dict(kind="residency_end", elapsed_s=180)])

    def summarize(self):
        ordered = sorted(self.rows, key=lambda r: r["seq"])
        return window_cycles(ordered, ordered[0], ordered[-1])

    def test_each_cycle_requires_its_own_release_frame_and_ack_evidence(self):
        first, second = self.summarize()
        self.assertEqual(first["settled_hidden_cpu"]["p50"], 0.3)
        self.assertTrue(first["core_receipt"] and second["released"])
        self.rows[3]["active_canvases"] = 1
        self.rows[7]["generation"] = 5
        first, second = self.summarize()
        self.assertFalse(first["released"] or first["core_receipt"])
        self.assertTrue(second["released"] and second["core_receipt"])

    def test_early_reopen_uses_observed_time_and_never_borrows_the_next_restore(self):
        first_restore = next(r for r in self.rows if r["seq"] == 61)
        first_restore.update(seq=45, elapsed_ms=135000)
        first, second = self.summarize()
        self.assertTrue(first["restored_before_scheduled_action"])
        self.assertEqual(first["hidden_s"], 45.0)
        self.assertFalse(second["restored_before_scheduled_action"])

    def test_later_cycle_or_other_process_cannot_supply_the_missing_frame(self):
        for update in ({"generation": 1}, {"pid": 11}):
            with self.subTest(update=update):
                self.rows[6].update(pid=10, generation=3)
                self.rows[6].update(update)
                with self.assertRaisesRegex(ValueError, "visible generation"):
                    self.summarize()

    def test_one_cycle_cannot_close_the_two_cycle_run(self):
        self.rows.pop(10)
        with self.assertRaisesRegex(ValueError, "both scheduled"):
            self.summarize()
