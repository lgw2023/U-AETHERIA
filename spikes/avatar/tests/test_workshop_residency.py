import unittest

from pet.workshop_residency_report import native_epoch


class ResidencyEpoch(unittest.TestCase):
    def setUp(self):
        identity = dict(generation=1, command_id="synthetic", operation="final", stages=["accepted", "started", "visual_committed", "completed"])
        self.event = dict(seq=1, playback_id=2, event="static", selection="待机")
        self.snapshot = dict(events=[self.event], dropped=0, active_timers=0, cached_images=1, expression_images=8)
        self.rows = [
            dict(kind="process_started", seq=1, pid=10),
            dict(kind="workshop_visual", seq=2, **identity, digest="test", trace_seq=1,
                 player={"selection": "待机"}, state="idle"),
            dict(kind="workshop_ack", seq=3, **identity),
            dict(kind="workshop_shutdown", seq=4, pid=10, snapshot=self.snapshot, timer_count=0,
                 poll={"reads": 4, "peak_in_flight": 1}),
            dict(kind="process_ended", seq=5, pid=10, returncode=0),
        ]

    def test_correlated_native_assignment(self):
        self.assertEqual(native_epoch(self.rows)["correlated_stages"], 1)

    def test_missing_ack(self):
        with self.assertRaises(ValueError):
            native_epoch(self.rows[:2] + self.rows[3:])

    def test_replaced_ungated_thinking_is_counted_separately(self):
        self.rows[1].update(state="speaking")
        self.rows.insert(1, dict(self.rows[1], seq=1, state="thinking", command_id="transient"))
        self.assertEqual(native_epoch(self.rows)["unconfirmed_transient_stages"], 1)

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
