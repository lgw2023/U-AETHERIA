"""Portable protocol/assertion tests; these fixtures are not AppKit evidence."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

from pet.qiguang_sample import load_cycle, prepare_sample, verify_sample
from run_qiguang_native import (CYCLE, NEUTRAL, REPOSITORY, NativeSession, TraceLedger,
                                cancelled_measurements, cycle_measurements, invalid_bundle, png_dimensions,
                                prepare_output, rss_sample, settled, snapshot_receipt)


ORIGIN = 100000.0


def state(route=NEUTRAL):
    return {"route": route, "player": {"selection": "待机", "frame": 0, "playing": False},
            "image_digest": "a" * 64, "active_timers": 0}


def event(seq, at, kind, frame, route, playback=7):
    return {"seq": seq, "at_ms": ORIGIN + at, "event": kind, "frame": frame,
            "selection": CYCLE if kind != "complete" else "待机",
            "image_key": route, "playback_id": playback}


def envelope(events, message=1, generation=1):
    at = events[-1]["at_ms"] + 1 if events else ORIGIN
    return {"kind": "trace", "message_seq": message, "player_generation": generation,
            "at_ms": at + 1, "captured_at_ms": at, "events": events, "dropped": 0,
            "cached_images": 16, "expression_images": 0, "active_timers": False}


def ledger_for(events):
    ledger = TraceLedger()
    ledger.append(envelope(events))
    return ledger


def chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def png(width, height):
    pixels = (b"\0" + b"\x22\x55\x99\xff" * width) * height
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


class NativeTraceAssertions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = {"cycle": load_cycle()[0]}

    def complete_events(self, overhead=0.7):
        at, events = 0.0, []
        for index, segment in enumerate(self.manifest["cycle"]["segments"]):
            events.append(event(index + 1, at, "frame", index, segment["route"]))
            at += segment["duration_ms"] + overhead
        events.append(event(len(events) + 1, at, "complete", 0, "portrait"))
        return events

    def cancelled_events(self):
        frames = self.complete_events()[:9]
        cancel = deepcopy(frames[-1])
        cancel.update(seq=10, event="cancel", at_ms=frames[-1]["at_ms"] + 30)
        return [*frames, cancel]

    def test_measurements_use_native_clock_and_preserve_read_and_return_holds(self):
        events = self.complete_events()
        for index, item in enumerate(events):
            item["received_at_ms"] = 9999999 + index * 4000
        ledger = ledger_for(events)
        measured = cycle_measurements(ledger, (1, 7), self.manifest, state())
        self.assertEqual(measured["configured_ms"], 8360)
        self.assertEqual(measured["measured_ms"], 8382.4)
        self.assertEqual(len(measured["segments"]), 32)
        reading = [segment for segment in measured["segments"] if segment["phase"] == "read"]
        self.assertEqual([(row["pose"], row["configured_ms"], row["measured_ms"]) for row in reading],
                         [("B06", 1600, 1600.7)])
        self.assertEqual(measured["segments"][17]["configured_ms"], 400)
        self.assertEqual(measured["segments"][-1]["measured_ms"], 300.7)

    def test_frame_omission_route_substitution_and_wrong_playback_are_rejected(self):
        for fault in ("missing", "route", "playback", "duplicate_complete", "frame_order"):
            with self.subTest(fault=fault):
                events = self.complete_events()
                if fault == "missing":
                    events.pop(8)
                elif fault == "route":
                    events[8]["image_key"] = "cycle/U06"
                elif fault == "playback":
                    events[8]["playback_id"] = 8
                elif fault == "frame_order":
                    events[8]["frame"] = 9
                else:
                    events.append(deepcopy(events[-1]))
                for index, item in enumerate(events, 1):
                    item["seq"] = index
                with self.assertRaises(ValueError):
                    cycle_measurements(ledger_for(events), (1, 7), self.manifest, state())

    def test_boundary_tolerance_cannot_hide_a_compressed_short_frame(self):
        events = self.complete_events(0)
        events[2]["at_ms"] += 70  # Both boundaries remain near configuration, but a 100 ms hold becomes 30.
        with self.assertRaisesRegex(ValueError, "frame 2 hold"):
            cycle_measurements(ledger_for(events), (1, 7), self.manifest, state())

    def test_delayed_frame_or_cumulative_drift_fails(self):
        events = self.complete_events(0)
        for item in events[8:]:
            item["at_ms"] += 160
        with self.assertRaisesRegex(ValueError, "hold"):
            cycle_measurements(ledger_for(events), (1, 7), self.manifest, state())
        with self.assertRaisesRegex(ValueError, "boundary|total"):
            cycle_measurements(ledger_for(self.complete_events(30)), (1, 7), self.manifest, state())

    def test_completion_requires_neutral_source_and_a_settled_timer(self):
        events = self.complete_events()
        events[-1]["image_key"] = "cycle/B06"
        with self.assertRaisesRegex(ValueError, "neutral portrait"):
            cycle_measurements(ledger_for(events), (1, 7), self.manifest, state())
        invalid = state()
        invalid["active_timers"] = 1
        with self.assertRaisesRegex(ValueError, "no active"):
            cycle_measurements(ledger_for(self.complete_events()), (1, 7), self.manifest, invalid)

    def test_cancellation_uses_actual_frame_and_observation_after_original_deadline(self):
        measured = cancelled_measurements(ledger_for(self.cancelled_events()), (1, 7), self.manifest, ORIGIN + 9000)
        self.assertEqual(measured["cancelled_frame"], 8)
        self.assertEqual(measured["cancelled_pose"], "M02")
        self.assertEqual(measured["observed_after_start_ms"], 9000)
        with self.assertRaisesRegex(ValueError, "before the original"):
            cancelled_measurements(ledger_for(self.cancelled_events()), (1, 7), self.manifest, ORIGIN + 8000)

    def test_old_timer_callback_after_reload_is_rejected(self):
        ledger = ledger_for(self.cancelled_events())
        later = deepcopy(self.cancelled_events()[-2])
        later.update(seq=11, event="frame", frame=9, image_key="cycle/T01", at_ms=ORIGIN + 8500)
        ledger.append(envelope([later], message=2))
        with self.assertRaisesRegex(ValueError, "no later assignments"):
            cancelled_measurements(ledger, (1, 7), self.manifest, ORIGIN + 9000)

    def test_reload_generation_allows_new_sequence_without_aliasing_old_playback(self):
        ledger = ledger_for(self.cancelled_events())
        new = event(1, 10000, "static", 0, "portrait", playback=7)
        new["selection"] = "待机"
        ledger.append(envelope([new], message=2, generation=2))
        self.assertEqual(len(ledger.playback((1, 7))), 10)
        self.assertEqual(len(ledger.playback((2, 7))), 1)
        self.assertEqual(cancelled_measurements(ledger, (1, 7), self.manifest, ORIGIN + 11000)["stale_events"], 0)

    def test_missing_duplicate_dropped_and_backward_trace_are_rejected(self):
        for fault in ("gap", "duplicate", "dropped", "backwards", "capture", "message", "generation"):
            with self.subTest(fault=fault):
                row = envelope(self.complete_events())
                if fault == "gap":
                    row["events"][4]["seq"] += 1
                elif fault == "duplicate":
                    row["events"][4]["seq"] -= 1
                elif fault == "dropped":
                    row["dropped"] = 1
                elif fault == "backwards":
                    row["events"][4]["at_ms"] = ORIGIN
                elif fault == "capture":
                    row["captured_at_ms"] = ORIGIN + 1
                elif fault == "message":
                    row["message_seq"] = 2
                else:
                    row["player_generation"] = 2
                with self.assertRaises(ValueError):
                    TraceLedger().append(row)

    def test_invalid_native_numbers_never_become_successful_measurements(self):
        for field, value in (("at_ms", float("nan")), ("at_ms", float("inf")), ("at_ms", 10 ** 500),
                             ("at_ms", "1"), ("frame", True), ("seq", 1.2), ("playback_id", False)):
            with self.subTest(field=field, value=value):
                row = envelope(self.complete_events())
                row["events"][2][field] = value
                with self.assertRaises(ValueError):
                    TraceLedger().append(row)

    def test_static_state_rejects_numeric_false_and_nonzero_frame(self):
        for field, value in (("playing", 0), ("frame", False), ("frame", 1)):
            invalid = state()
            invalid["player"][field] = value
            with self.assertRaises(ValueError):
                settled(invalid, NEUTRAL)
        invalid = state()
        invalid["active_timers"] = 0.0
        with self.assertRaises(ValueError):
            settled(invalid, NEUTRAL)

    def test_resource_limits_reject_extra_cache_legacy_sheets_and_multiple_timers(self):
        for field, value in (("cached_images", -1), ("cached_images", 44), ("cached_images", True),
                             ("expression_images", 1), ("active_timers", 2),
                             ("active_timers", -1), ("active_timers", 0.5), ("active_timers", "0")):
            with self.subTest(field=field, value=value):
                row = envelope(self.complete_events())
                row[field] = value
                with self.assertRaises(ValueError):
                    TraceLedger().append(row)
        ledger = TraceLedger()
        first = envelope(self.cancelled_events())
        first.update(cached_images=43, active_timers=True)
        ledger.append(first)
        second = envelope([event(1, 10000, "static", 0, "portrait")], message=2, generation=2)
        second["cached_images"] = 3
        ledger.append(second)
        third = envelope([event(2, 11000, "static", 0, "portrait")], message=3, generation=2)
        third["cached_images"] = 8
        ledger.append(third)
        self.assertEqual(ledger.resources[1]["cached_images_peak"], 43)
        self.assertEqual(ledger.resources[1]["active_timers_peak"], 1)
        self.assertEqual(ledger.resources[2]["cached_images_peak"], 8)
        self.assertEqual(ledger.resources[2]["expression_images_peak"], 0)
        self.assertEqual(ledger.resources[2]["trace_batches"], 2)


class NativeEvidenceAssertions(unittest.TestCase):
    def test_png_dimensions_crc_and_truncation(self):
        valid = png(186, 248)
        self.assertEqual(png_dimensions(valid), (186, 248))
        corrupt = bytearray(valid)
        corrupt[42] ^= 1
        header = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 186, 248, 8, 6, 0, 0, 0))
        no_pixels = header + chunk(b"IEND", b"")
        invalid_pixels = header + chunk(b"IDAT", b"invalid-zlib") + chunk(b"IEND", b"")
        for malformed in (bytes(corrupt), valid[:-1], valid + b"extra", b"not-png", no_pixels, invalid_pixels):
            with self.subTest(size=len(malformed)), self.assertRaises(ValueError):
                png_dimensions(malformed)

    def capture(self, root):
        files = []
        for scale in (1, 2):
            for background in ("light", "dark"):
                data = png(186 * scale, 248 * scale)
                name = f"neutral-{scale}x-{background}.png"
                (root / name).write_bytes(data)
                files.append({"file": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                              "width_px": 186 * scale, "height_px": 248 * scale,
                              "render_scale": scale, "background": background,
                              "render_scale_kind": "offscreen_render_scale"})
        receipt = {"files": files, "state": state()}
        (root / "neutral.json").write_text(json.dumps(receipt))
        return receipt

    def test_snapshot_checks_all_four_files_and_paired_state(self):
        with TemporaryDirectory(dir=REPOSITORY.parent) as temp:
            root = Path(temp)
            receipt = self.capture(root)
            self.assertEqual(len(snapshot_receipt(receipt, root, "neutral")), 4)
            pair = deepcopy(receipt)
            pair["state"]["route"] = "half/E02"
            (root / "neutral.json").write_text(json.dumps(pair))
            with self.assertRaisesRegex(ValueError, "paired native state"):
                snapshot_receipt(receipt, root, "neutral")

    def test_snapshot_cannot_escape_directory_or_relabel_physical_density(self):
        with TemporaryDirectory(dir=REPOSITORY.parent) as temp:
            root = Path(temp)
            for fault in ("escape", "density", "hash", "dimensions", "duplicate"):
                with self.subTest(fault=fault):
                    receipt = self.capture(root)
                    if fault == "escape":
                        receipt["files"][0]["file"] = "../outside.png"
                    elif fault == "density":
                        receipt["files"][0]["render_scale_kind"] = "physical-display"
                    elif fault == "hash":
                        receipt["files"][0]["sha256"] = "0" * 64
                    elif fault == "dimensions":
                        receipt["files"][0]["width_px"] = 187
                    else:
                        receipt["files"][1] = deepcopy(receipt["files"][0])
                    with self.assertRaises(ValueError):
                        snapshot_receipt(receipt, root, "neutral")

    def test_output_requires_an_absolute_fresh_directory_outside_checkout(self):
        with self.assertRaises(ValueError):
            prepare_output(Path("relative-output"))
        with self.assertRaises(ValueError):
            prepare_output(REPOSITORY / "qiguang-private-evidence")
        with TemporaryDirectory(dir=REPOSITORY.parent) as temp:
            with self.assertRaises(FileExistsError):
                prepare_output(Path(temp))
            self.assertTrue(prepare_output(Path(temp) / "new").is_dir())

    def test_output_rejects_a_dangling_leaf_symlink_without_creating_its_target(self):
        with TemporaryDirectory(dir=REPOSITORY.parent) as temp:
            root = Path(temp)
            link, target = root / "link", root / "target"
            link.symlink_to(target, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "symlink"):
                prepare_output(link)
            self.assertFalse(target.exists())

    def test_rss_records_actual_ps_value_or_explicitly_not_measured(self):
        with patch("run_qiguang_native.subprocess.run", return_value=subprocess.CompletedProcess(
                [], 0, stdout=" 12345\n", stderr="")):
            measured = rss_sample(123, "static-checkpoint")
        self.assertEqual((measured["status"], measured["unit"], measured["value"]), ("measured", "KiB", 12345))
        for result in (subprocess.CompletedProcess([], 1, stdout="", stderr="error"),
                       subprocess.CompletedProcess([], 0, stdout="0\n", stderr=""),
                       subprocess.CompletedProcess([], 0, stdout="12\n34\n", stderr="")):
            with patch("run_qiguang_native.subprocess.run", return_value=result):
                missing = rss_sample(123, "static-checkpoint")
            self.assertEqual(missing["status"], "not_measured")
            self.assertNotIn("value", missing)
        with patch("run_qiguang_native.subprocess.run", side_effect=FileNotFoundError):
            missing = rss_sample(123, "static-checkpoint")
        self.assertEqual(missing["status"], "not_measured")
        self.assertNotIn("value", missing)

    def test_invalid_reload_fixture_changes_receipt_without_changing_confirmed_pngs(self):
        with TemporaryDirectory(dir=REPOSITORY.parent) as temp:
            root = Path(temp)
            sample = prepare_sample(root / "sample", synthetic=True)
            manifest = verify_sample(sample)
            before = {item["path"]: hashlib.sha256((sample.parent / item["path"]).read_bytes()).hexdigest()
                      for item in manifest["assets"].values()}
            invalid = invalid_bundle(sample, manifest, root)
            # The bad fixture contains all actual files; rejection is for its
            # altered digest, not an accidentally missing images directory.
            self.assertTrue(all((invalid.parent / name).is_file() for name in before))
            with self.assertRaises(ValueError):
                verify_sample(invalid)
            self.assertEqual(verify_sample(sample), manifest)
            self.assertEqual({name: hashlib.sha256((sample.parent / name).read_bytes()).hexdigest()
                              for name in before}, before)


# A tiny transport peer exercises pipe/journal/EOF cleanup only. It has no
# animation implementation, pixels or native-acceptance result.
TRANSPORT_PEER = r'''
import json, pathlib, sys, time
root = pathlib.Path(sys.argv[1])
journal = (root / "session.ndjson").open("w")
sequence = 0
def emit(row):
    global sequence
    sequence += 1
    row.update(message_seq=sequence, player_generation=1, at_ms=time.monotonic()*1000)
    line = json.dumps(row)
    journal.write(line+"\n"); journal.flush()
    print(line, flush=True)
emit({"kind":"ready"})
reason = "eof"
for line in sys.stdin:
    request = json.loads(line)
    emit({"kind":"ack", "request_id":request["request_id"], "op":request["op"], "ok":True})
    if request["op"] == "quit":
        reason = "quit"
        break
emit({"kind":"shutdown", "reason":reason, "active_timers":0,
      "trace_timer_active":False, "asset_routes":0, "cached_images":0})
journal.close()
'''


class NativeTransport(unittest.TestCase):
    def test_request_correlation_journal_and_quit_or_eof_cleanup(self):
        with TemporaryDirectory(dir=REPOSITORY.parent) as temp:
            for eof in (False, True):
                with self.subTest(eof=eof):
                    directory = Path(temp) / str(eof)
                    session = NativeSession([sys.executable, "-u", "-c", TRANSPORT_PEER, str(directory)], directory)
                    try:
                        session.wait(lambda row: row.get("kind") == "ready")
                        self.assertEqual(session.request("state")["op"], "state")
                        result = session.quit(eof=eof)
                        self.assertTrue(result["journal_matches_stdout"])
                        self.assertEqual(result["exit_code"], 0)
                        self.assertEqual(result["surviving_processes"], 0)
                    finally:
                        session.close()

    def test_malformed_stdout_fails_promptly_and_process_is_cleaned_up(self):
        with TemporaryDirectory(dir=REPOSITORY.parent) as temp:
            directory = Path(temp) / "malformed"
            session = NativeSession([sys.executable, "-u", "-c",
                                     "import time; print('not-json', flush=True); time.sleep(20)"], directory)
            try:
                with self.assertRaises(ValueError):
                    session.wait(lambda row: row.get("kind") == "ready", timeout=2)
            finally:
                session.close()
            self.assertIsNotNone(session.process.poll())


if __name__ == "__main__":
    unittest.main()
