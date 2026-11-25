import unittest

from pet.workshop_residency_report import historical_receipts, native_epoch, receipt_counts


class ResidencyEpoch(unittest.TestCase):
    def setUp(self):
        identity = dict(core_epoch="core", turn_id="turn", generation=1, command_id="synthetic", operation="final", stages=["accepted", "started", "visual_committed", "completed"])
        self.event = dict(seq=1, playback_id=2, event="static", selection="待机")
        self.snapshot = dict(events=[self.event], dropped=0, active_timers=0, cached_images=1, expression_images=8)
        self.rows = [
            dict(kind="process_started", seq=1, pid=10),
            dict(kind="workshop_visual", seq=2, **identity, digest="test", trace_seq=1,
                 player={"selection": "待机"}, state="idle"),
            dict(kind="workshop_attempt", seq=3, attempt=1, **identity),
            dict(kind="workshop_ack", seq=4, attempt=1, **identity),
            dict(kind="workshop_shutdown", seq=4, pid=10, snapshot=self.snapshot, timer_count=0,
                 poll={"reads": 4, "peak_in_flight": 1}),
            dict(kind="process_ended", seq=5, pid=10, returncode=0),
        ]

    def test_correlated_native_assignment(self):
        self.assertEqual(native_epoch(self.rows)["correlated_stages"], 1)

    def test_missing_ack(self):
        with self.assertRaises(ValueError):
            native_epoch(self.rows[:3] + self.rows[4:])

    def test_speaking_cannot_cover_another_command(self):
        self.rows[1].update(state="speaking")
        self.rows.insert(1, dict(self.rows[1], seq=1, state="thinking", command_id="transient"))
        with self.assertRaisesRegex(ValueError, "unsettled"):
            native_epoch(self.rows)

    def test_cumulative_confirmation_counts_one_response(self):
        self.rows.insert(1, dict(self.rows[1], seq=1, stages=["accepted"]))
        counts = native_epoch(self.rows)
        self.assertEqual((counts["native_stages"], counts["send_attempts"], counts["core_ack_responses"],
                          counts["cumulative_only_stages"]), (2, 1, 1, 1))

    def test_unfinished_attempt_is_visible_even_with_prefix_coverage(self):
        first = dict(self.rows[1], stages=["accepted"])
        self.rows[1:1] = [first, dict(first, kind="workshop_attempt", attempt=1)]
        self.assertEqual(receipt_counts(self.rows)["unfinished_attempts"], 1)
        with self.assertRaisesRegex(ValueError, "unsettled"):
            native_epoch(self.rows)

    def test_explicit_outcomes_require_reasons_and_attempts(self):
        for kind, field in (("workshop_rejected", "core_rejections"),
                            ("workshop_local_end", "local_terminations")):
            rows = self.rows[:4]
            if kind == "workshop_local_end":
                rows.pop(2)
            rows[-1] = dict(rows[-1], kind=kind, reason="synthetic")
            report = receipt_counts(rows)
            self.assertEqual(report[field], {"synthetic": 1})
            self.assertEqual((report["pending_stages"], report["unfinished_attempts"]), (0, 0))

    def test_legacy_log_preserves_missing_response_and_attempt_uncertainty(self):
        rows = [r.copy() for r in self.rows if r["kind"] != "workshop_attempt"]
        rows[1].pop("core_epoch")
        rows[1].pop("turn_id")
        missing = dict(rows[1], seq=1, stages=["accepted", "started"])
        rows.insert(1, missing)
        counts = historical_receipts(rows)
        self.assertEqual((counts["native_stages"], counts["core_ack_responses"], counts["send_attempts"]),
                         (2, 1, None))
        self.assertEqual(counts["unconfirmed"][0]["core_epoch"], "core")
        with self.assertRaisesRegex(ValueError, "unconfirmed legacy"):
            native_epoch(rows, historical=True)

    def test_reject_retired_frame(self):
        self.event["event"] = "cancel"
        self.snapshot["events"].append(dict(self.event, seq=2, event="frame"))
        with self.assertRaisesRegex(ValueError, "retired playback"):
            native_epoch(self.rows)

    def test_reject_trace_loss(self):
        self.snapshot["dropped"] = 1
        with self.assertRaisesRegex(ValueError, "lost assignments"):
            native_epoch(self.rows)

    def test_reject_wrong_receipt_pose(self):
        self.rows[1]["player"]["selection"] = "工作"
        with self.assertRaisesRegex(ValueError, "pose disagrees"):
            native_epoch(self.rows)

    def test_reject_timer_at_shutdown(self):
        self.rows[-2]["timer_count"] = 1
        with self.assertRaisesRegex(ValueError, "timer survived"):
            native_epoch(self.rows)
