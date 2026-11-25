from copy import deepcopy
import unittest

from pet.workshop_trace import verify_eating, verify_interruption


KEYS = [f"workshop/frame-synthetic-{index}" for index in range(4)]
ORIGIN = 950000.0


def event(seq, at, kind, frame, key, selection="休闲", playback=17):
    return {"seq": seq, "playback_id": playback, "at_ms": ORIGIN + at,
            "event": kind, "selection": selection, "frame": frame, "image_key": key}


def snapshot(events, selection="待机", captured=5602):
    return {"events": events, "capacity": 256, "dropped": 0,
            "cached_images": 21, "expression_images": 8, "active_timers": False,
            "captured_at_ms": ORIGIN + captured,
            "state": {"selection": selection, "frame": 0, "playing": False}}


def eating():
    return snapshot([
        event(101, 0, "frame", 0, KEYS[0]),
        event(102, 371, "frame", 1, KEYS[1]),
        event(103, 734, "frame", 2, KEYS[2]),
        event(104, 1097, "frame", 3, KEYS[3]),
        event(105, 4525, "complete", 0, "portrait", "待机"),
    ])


def interrupted():
    return snapshot([
        event(301, 0, "frame", 0, KEYS[0]),
        event(302, 370, "frame", 1, KEYS[1]),
        event(303, 730, "frame", 2, KEYS[2]),
        event(304, 1000, "cancel", 2, KEYS[2]),
        event(305, 1001, "static", 0, "expression/2", "惊讶", 18),
    ], "惊讶")


def resequence(record):
    for index, row in enumerate(record["events"], 1):
        row["seq"] = index


class EatingTrace(unittest.TestCase):
    def test_native_measurement_ignores_transport_delays_and_preserves_input(self):
        record = eating()
        record["elapsed_ms"] = 999999999
        for index, row in enumerate(record["events"]):
            row["received_at_ms"] = index * 5000
        before = deepcopy(record)
        measured = verify_eating(record, KEYS)
        self.assertEqual(record, before)
        self.assertEqual([row["boundary_ms"] for row in measured["frames"]], [0, 371, 734, 1097])
        self.assertEqual([row["duration_ms"] for row in measured["frames"]], [371, 363, 363, 3428])
        self.assertEqual(measured["total_ms"], 4525)
        self.assertTrue(measured["image_keys_verified"])
        self.assertEqual(measured["evidence"], "native_image_assignment")

    def test_missing_frame_wrong_order_or_mixed_playback_cannot_pass(self):
        for fault in ("missing", "reordered", "mixed_id"):
            with self.subTest(fault=fault):
                record = eating()
                if fault == "missing":
                    record["events"].pop(2)
                    resequence(record)
                elif fault == "reordered":
                    record["events"][1]["frame"], record["events"][2]["frame"] = 2, 1
                else:
                    record["events"][2]["playback_id"] = 18
                with self.assertRaises(ValueError):
                    verify_eating(record)

    def test_second_playback_cannot_supply_or_repeat_completion(self):
        for fault in ("wrong_completion_id", "duplicate_completion", "replay"):
            with self.subTest(fault=fault):
                record = eating()
                if fault == "wrong_completion_id":
                    record["events"][-1]["playback_id"] = 18
                elif fault == "duplicate_completion":
                    record["events"].append(event(106, 4526, "complete", 0, "portrait", "待机"))
                else:
                    record["events"].append(event(106, 5000, "frame", 0, KEYS[0], playback=18))
                with self.assertRaises(ValueError):
                    verify_eating(record)

    def test_opposing_boundary_errors_do_not_hide_a_compressed_pose(self):
        record = eating()
        for row, at in zip(record["events"], (0, 580, 610, 1090, 4510)):
            row["at_ms"] = ORIGIN + at
        # Every boundary is within 220 ms, but frame 1 only lasts 30 ms.
        with self.assertRaisesRegex(ValueError, "frame 1 hold"):
            verify_eating(record)

    def test_late_boundary_early_end_and_zero_hold_are_rejected(self):
        for times in ((0, 650, 1010, 1370, 4790), (0, 370, 730, 1090, 4100), (0, 370, 370, 1090, 4510)):
            with self.subTest(times=times):
                record = eating()
                for row, at in zip(record["events"], times):
                    row["at_ms"] = ORIGIN + at
                with self.assertRaises(ValueError):
                    verify_eating(record)

    def test_route_order_and_idle_assignment_are_verified(self):
        record = eating()
        record["events"][1]["image_key"] = KEYS[2]
        with self.assertRaisesRegex(ValueError, "image routes"):
            verify_eating(record, KEYS)
        self.assertFalse(verify_eating(record)["image_keys_verified"])
        record = eating()
        record["events"][-1]["image_key"] = KEYS[3]
        with self.assertRaisesRegex(ValueError, "idle portrait"):
            verify_eating(record)

    def test_lost_duplicated_or_reordered_trace_is_not_accepted_as_complete(self):
        for fault in ("dropped", "gap", "duplicate_seq", "backwards", "overflow"):
            with self.subTest(fault=fault):
                record = eating()
                if fault == "dropped":
                    record["dropped"] = 1
                elif fault == "gap":
                    record["events"][1]["seq"] += 1
                elif fault == "duplicate_seq":
                    record["events"][1]["seq"] -= 1
                elif fault == "backwards":
                    record["events"][2]["at_ms"] = ORIGIN + 100
                else:
                    record["capacity"] = 4
                with self.assertRaises(ValueError):
                    verify_eating(record)

    def test_nonfinite_or_invalid_native_numbers_fail_closed(self):
        for field, value in (("at_ms", float("nan")), ("at_ms", float("inf")),
                             ("at_ms", -1), ("at_ms", "734"), ("at_ms", 10 ** 400),
                             ("frame", True), ("playback_id", True), ("seq", 1.5)):
            with self.subTest(field=field, value=value):
                record = eating()
                record["events"][2][field] = value
                with self.assertRaises(ValueError):
                    verify_eating(record)
        for captured in (float("nan"), float("inf"), ORIGIN + 4000):
            with self.subTest(captured=captured):
                record = eating()
                record["captured_at_ms"] = captured
                with self.assertRaises(ValueError):
                    verify_eating(record)

    def test_completion_requires_settled_native_state_and_no_timer(self):
        for fault in ("timer", "selection", "playing", "frame_bool"):
            with self.subTest(fault=fault):
                record = eating()
                if fault == "timer":
                    record["active_timers"] = True
                elif fault == "selection":
                    record["state"]["selection"] = "休闲"
                elif fault == "playing":
                    record["state"]["playing"] = 0
                else:
                    record["state"]["frame"] = False
                with self.assertRaises(ValueError):
                    verify_eating(record)


class InterruptedTrace(unittest.TestCase):
    def test_replacement_stays_set_after_original_clip_deadline(self):
        measured = verify_interruption(interrupted())
        self.assertEqual(measured["playback_id"], 17)
        self.assertEqual(measured["replacement_playback_id"], 18)
        self.assertEqual(measured["cancelled_at_ms"], 1000)
        self.assertEqual(measured["observed_ms"], 5602)
        self.assertEqual(measured["replacement_held_ms"], 4601)
        self.assertEqual(measured["active_timers"], 0)

    def test_old_frame_or_completion_after_replacement_is_rejected(self):
        for stale in (event(306, 4800, "frame", 3, KEYS[3]),
                      event(306, 4800, "complete", 0, "portrait", "待机")):
            with self.subTest(event=stale["event"]):
                record = interrupted()
                record["events"].append(stale)
                # Even a claimed final surprise state cannot hide stale assignments.
                with self.assertRaisesRegex(ValueError, "no later assignments"):
                    verify_interruption(record)

    def test_missing_cancel_mixed_id_and_wrong_replacement_image_fail(self):
        for fault in ("missing_cancel", "cancel_id", "replacement_id", "replacement_image", "cancel_frame"):
            with self.subTest(fault=fault):
                record = interrupted()
                if fault == "missing_cancel":
                    record["events"].pop(3)
                    resequence(record)
                elif fault == "cancel_id":
                    record["events"][3]["playback_id"] = 18
                elif fault == "replacement_id":
                    record["events"][4]["playback_id"] = 17
                elif fault == "replacement_image":
                    record["events"][4]["image_key"] = "expression/7"
                else:
                    record["events"][3]["frame"] = 1
                with self.assertRaises(ValueError):
                    verify_interruption(record)

    def test_short_observation_and_live_timer_do_not_prove_cancellation(self):
        for fault in ("early", "timer", "wrong_final_state"):
            with self.subTest(fault=fault):
                record = interrupted()
                if fault == "early":
                    record["captured_at_ms"] = ORIGIN + 4000
                elif fault == "timer":
                    record["active_timers"] = 1
                else:
                    record["state"]["selection"] = "待机"
                with self.assertRaises(ValueError):
                    verify_interruption(record)

    def test_idle_replacement_uses_new_selection_id_and_portrait(self):
        record = interrupted()
        record["events"][-1].update(selection="待机", image_key="portrait")
        record["state"]["selection"] = "待机"
        self.assertEqual(verify_interruption(record, "待机")["replacement"], "待机")


if __name__ == "__main__":
    unittest.main()
