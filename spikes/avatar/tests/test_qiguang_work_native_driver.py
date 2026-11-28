"""Portable work-profile assertions; the fixtures do not execute AppKit."""

from copy import deepcopy
import unittest

from pet.qiguang_work_sample import CONTROL_POLICY, SCHEMA, load_sequence
from run_qiguang_work_native import (CLIP, ENTRY, FINAL, ROUTES, WorkTraceLedger,
    bound_state, cancelled_measurements, closing_measurements, runtime_binding,
    snapshots_equal)

ORIGIN = 100000.


def state(manifest, route=FINAL):
    asset = manifest["assets"][route]
    return {"route": route, "player": {"selection": route, "frame": 0, "playing": False},
        "image_digest": "a" * 64, "active_timers": 0, "asset_routes": 4, "unique_png": 4,
        "viewport_pt": [186, 248], "source_sha256": asset["sha256"],
        "source_size_px": [asset["width"], asset["height"]], "sequence": manifest["sequence"],
        "control_policy": manifest["control_policy"], "pause_resume_supported": False}


def event(seq, at, kind, frame, route, playback=7):
    return {"seq": seq, "at_ms": ORIGIN + at, "event": kind, "frame": frame,
        "selection": "待机" if kind == "complete" else CLIP,
        "image_key": route, "playback_id": playback}


def envelope(events, *, cache=4, generation=1, message=1):
    at = events[-1]["at_ms"] + 1 if events else ORIGIN
    return {"kind": "trace", "message_seq": message, "player_generation": generation,
        "at_ms": at + 1, "captured_at_ms": at, "events": events, "dropped": 0,
        "cached_images": cache, "expression_images": 0, "active_timers": False}


def ledger_for(events):
    ledger = WorkTraceLedger()
    ledger.append(envelope(events))
    return ledger


class WorkTraceAssertions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = {"sequence": load_sequence()[0], "control_policy": CONTROL_POLICY,
            "schema": SCHEMA, "input_kind": "original",
            "source_commit": "b" * 40,
            "assets": {route: {"sha256": str(index) * 64, "width": 1086, "height": 1448}
                       for index, route in enumerate(ROUTES)}}

    def complete_events(self, extra=.7):
        at, events = 0., []
        for index, segment in enumerate(self.manifest["sequence"]["segments"]):
            events.append(event(index + 1, at, "frame", index, segment["route"]))
            at += segment["duration_ms"] + extra
        return events + [event(5, at, "complete", 0, "portrait")]

    def measure(self, events, final=None):
        return closing_measurements(ledger_for(events), (1, 7), self.manifest,
                                    final or state(self.manifest), "a" * 64)

    def cancelled_events(self, frame=2):
        events = self.complete_events()[:frame + 1]
        last = events[-1]
        return events + [event(frame + 2, last["at_ms"] - ORIGIN + 20,
                               "cancel", frame, ROUTES[frame])]

    def test_native_clock_includes_closed_hold_and_ignores_receipt_delay(self):
        events = self.complete_events()
        for index, row in enumerate(events):
            row["received_at_ms"] = 9999999 + index * 4000
        result = self.measure(events)
        self.assertEqual(result["configured_ms"], 1200)
        self.assertEqual(result["measured_ms"], 1202.8)
        self.assertEqual([s["measured_ms"] for s in result["segments"]], [240.7, 240.7, 180.7, 540.7])
        self.assertEqual(result["completion_route"], FINAL)
        self.assertEqual(result["completion_internal_alias"], "portrait")

    def test_missing_reordered_substituted_frames_and_wrong_playback_are_rejected(self):
        for fault in ("missing", "order", "route", "playback", "selection"):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                events = self.complete_events()
                if fault == "missing":
                    events.pop(2)
                    for seq, row in enumerate(events, 1):
                        row["seq"] = seq
                elif fault == "order": events[2]["frame"] = 1
                elif fault == "route": events[2]["image_key"] = ENTRY
                elif fault == "playback": events[2]["playback_id"] = 8
                else: events[2]["selection"] = "cycle-r02-full"
                self.measure(events)

    def test_completion_is_once_and_uses_actual_player_alias(self):
        for fault in ("duplicate", "selection", "route", "frame", "missing"):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                events = self.complete_events()
                if fault == "duplicate":
                    extra = deepcopy(events[-1]); extra["seq"] += 1
                    events.append(extra)
                elif fault == "selection": events[-1]["selection"] = CLIP
                elif fault == "route": events[-1]["image_key"] = FINAL
                elif fault == "frame": events[-1]["frame"] = 3
                else: events.pop()
                self.measure(events)

    def test_short_final_hold_is_rejected_even_when_all_poses_appeared(self):
        events = self.complete_events(0)
        events[-1]["at_ms"] = events[-2]["at_ms"] + 100
        with self.assertRaises(ValueError): self.measure(events)

    def test_accumulated_lateness_cannot_hide_inside_individual_allowances(self):
        with self.assertRaises(ValueError): self.measure(self.complete_events(50))

    def test_completion_must_retain_wp03_and_its_rendered_digest(self):
        for final in (state(self.manifest, ENTRY), {**state(self.manifest), "image_digest": "f" * 64}):
            with self.subTest(final=final["route"]), self.assertRaises(ValueError):
                self.measure(self.complete_events(), final)

    def test_each_cancelled_prefix_has_its_actual_last_frame(self):
        for frame in range(4):
            measured = cancelled_measurements(ledger_for(self.cancelled_events(frame)), (1, 7),
                                               self.manifest, ORIGIN + 1500)
            self.assertEqual(measured["cancelled_frame"], frame)
            self.assertEqual(measured["assigned_frames"], frame + 1)
            self.assertEqual(measured["stale_events"], 0)

    def test_cancel_observation_must_extend_past_original_deadline(self):
        with self.assertRaises(ValueError):
            cancelled_measurements(ledger_for(self.cancelled_events()), (1, 7), self.manifest, ORIGIN + 1199)

    def test_stale_assignment_or_complete_after_cancel_is_rejected(self):
        for kind, frame, route in (("frame", 3, FINAL), ("complete", 0, "portrait")):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                events = self.cancelled_events()
                events.append(event(5, 1400, kind, frame, route))
                cancelled_measurements(ledger_for(events), (1, 7), self.manifest, ORIGIN + 1500)

    def test_cancel_cannot_claim_another_frame_or_source(self):
        for field, value in (("frame", 0), ("image_key", ENTRY), ("selection", "待机")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                events = self.cancelled_events(); events[-1][field] = value
                cancelled_measurements(ledger_for(events), (1, 7), self.manifest, ORIGIN + 1500)

    def test_work_cache_limit_is_four_and_common_trace_guards_remain(self):
        self.assertEqual(len(ledger_for(self.complete_events()).events), 5)
        for field, value in (("cached_images", 5), ("cached_images", True),
                             ("message_seq", 2), ("dropped", 1), ("expression_images", 1)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                row = envelope(self.complete_events()); row[field] = value
                WorkTraceLedger().append(row)

    def test_state_binds_route_to_original_identity_and_capability(self):
        self.assertEqual(bound_state(state(self.manifest), self.manifest, FINAL), "a" * 64)
        for field, value in (("source_sha256", "f" * 64), ("source_size_px", [186, 248]),
                             ("asset_routes", 43), ("unique_png", 3), ("pause_resume_supported", True),
                             ("sequence", {}), ("control_policy", {}), ("active_timers", 1)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                bad = deepcopy(state(self.manifest)); bad[field] = value
                bound_state(bad, self.manifest, FINAL)

    def test_runtime_requires_same_clean_build_sample_and_frozen_manifest_hash(self):
        summary = {"checkout": {"head": "b" * 40}, "manifest_sha256": "c" * 64, "input_kind": "original"}
        ready = {"source_commit": "b" * 40, "manifest_sha256": "c" * 64,
                 "sample_schema": SCHEMA, "input_kind": "original",
                 "build_source_commit": "b" * 40, "build_source_dirty": False}
        runtime_binding(ready, self.manifest, summary)
        for field, value in (("source_commit", "d" * 40), ("manifest_sha256", "d" * 64),
                             ("sample_schema", "qiguang-sample/v1"), ("input_kind", "synthetic"),
                             ("build_source_commit", "d" * 40), ("build_source_dirty", True)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                runtime_binding({**ready, field: value}, self.manifest, summary)
        with self.assertRaises(ValueError):
            runtime_binding(ready, {**self.manifest, "source_commit": "d" * 40}, summary)


class SnapshotIdentityAssertions(unittest.TestCase):
    def files(self):
        return [{"render_scale": scale, "background": background, "bytes": 100 + scale,
                 "sha256": ("a" if background == "light" else "b") * 64,
                 "width_px": 186 * scale, "height_px": 248 * scale}
                for scale in (1, 2) for background in ("light", "dark")]

    def test_exact_four_pngs_imply_pixel_identity_independent_of_list_order(self):
        result = snapshots_equal(self.files(), self.files()[::-1])
        self.assertEqual(result["equal_files"], 4)
        self.assertEqual(result["comparison"], "exact_png_bytes")

    def test_missing_duplicate_or_changed_snapshot_is_rejected(self):
        for fault in ("missing", "duplicate", "digest", "size"):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                actual = self.files()
                if fault == "missing": actual.pop()
                elif fault == "duplicate": actual[1] = deepcopy(actual[0])
                elif fault == "digest": actual[0]["sha256"] = "f" * 64
                else: actual[0]["width_px"] += 1
                snapshots_equal(self.files(), actual)


if __name__ == "__main__":
    unittest.main()
