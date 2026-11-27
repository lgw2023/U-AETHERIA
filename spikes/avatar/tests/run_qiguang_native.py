#!/usr/bin/env python3
"""Exercise ART-W06 through the real AppKit sample's NDJSON control channel.

Run on macOS with either --synthetic or --sample ORIGINAL/sample.json. All
evidence stays in a new directory outside the checkout. Portable tests import
the trace assertions; they do not substitute for this native execution.
"""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import zlib

AVATAR = Path(__file__).resolve().parents[1]
REPOSITORY = AVATAR.parents[1]
sys.path.insert(0, str(AVATAR))

CYCLE = "cycle-r02-full"
NEUTRAL = "full/E02"
HOLD_EARLY_MS = 15
HOLD_LATE_MS = 150
TOTAL_EARLY_MS = 30
TOTAL_LATE_MS = 650


def require(condition, message):
    if not condition:
        raise ValueError(message)


def integer(value, label, minimum=0):
    require(type(value) is int and value >= minimum, f"{label} must be an integer >= {minimum}")
    return value


def milliseconds(value, label):
    try:
        valid = type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        valid = False
    require(valid, f"{label} must be finite nonnegative native milliseconds")
    return value


def settled(state, route):
    require(isinstance(state, dict), "native state must be an object")
    player = state.get("player", {})
    require(player.get("playing") is False and type(player.get("frame")) is int
            and player["frame"] == 0 and type(state.get("active_timers")) in (bool, int)
            and state["active_timers"] == 0,
            "static state must have frame zero and no active playback timer")
    require(state.get("route") == route, f"expected static route {route}")
    digest = state.get("image_digest")
    require(isinstance(digest, str) and len(digest) == 64 and
            all(character in "0123456789abcdef" for character in digest), "native image digest is missing")
    return digest


class TraceLedger:
    """Keep message order and the player's own per-generation trace identities."""

    def __init__(self):
        self.rows = []
        self.events = []
        self.last_sequence = {}
        self.last_time = {}
        self.resources = {}
        self.generation = 0

    def append(self, row):
        require(isinstance(row, dict), "native NDJSON row must be an object")
        require(integer(row.get("message_seq"), "message_seq", 1) == len(self.rows) + 1,
                "native message sequence is duplicated, reordered or incomplete")
        at = milliseconds(row.get("at_ms"), "message at_ms")
        if self.rows:
            require(at >= self.rows[-1]["at_ms"], "native message time moved backwards")
        generation = integer(row.get("player_generation"), "player_generation", 1)
        require(generation in (self.generation, self.generation + 1),
                "native player generation skipped or moved backwards")
        if row.get("kind") == "trace":
            require(integer(row.get("dropped"), "dropped") == 0, "native trace dropped events")
            cached = integer(row.get("cached_images"), "cached_images")
            expressions = integer(row.get("expression_images"), "expression_images")
            active = row.get("active_timers")
            require(cached <= 43, "native route cache exceeds the 43-route sample")
            require(expressions == 0, "native sample unexpectedly loaded the legacy expression-sheet cache")
            require(type(active) in (bool, int) and active in (0, 1),
                    "native sample must have zero or one active playback timer")
            peaks = self.resources.setdefault(generation, {"player_generation": generation,
                "cached_images_peak": 0, "expression_images_peak": 0, "active_timers_peak": 0,
                "trace_batches": 0})
            peaks["cached_images_peak"] = max(peaks["cached_images_peak"], cached)
            peaks["expression_images_peak"] = max(peaks["expression_images_peak"], expressions)
            peaks["active_timers_peak"] = max(peaks["active_timers_peak"], int(active))
            peaks["trace_batches"] += 1
            events = row.get("events")
            require(isinstance(events, list), "native trace events must be a list")
            captured = milliseconds(row.get("captured_at_ms"), "captured_at_ms")
            require(captured <= at, "trace capture occurs after its envelope")
            for event in events:
                require(isinstance(event, dict), "native trace event must be an object")
                seq = integer(event.get("seq"), "event seq", 1)
                require(seq == self.last_sequence.get(generation, 0) + 1,
                        "native trace sequence is duplicated, reordered or incomplete")
                event_at = milliseconds(event.get("at_ms"), "event at_ms")
                require(self.last_time.get(generation, 0) <= event_at <= captured,
                        "native event time moved backwards or exceeds capture time")
                integer(event.get("playback_id"), "playback_id", 1)
                integer(event.get("frame"), "frame")
                require(event.get("event") in ("frame", "static", "cancel", "complete"),
                        "unknown native player event")
                for field in ("selection", "image_key"):
                    require(isinstance(event.get(field), str) and bool(event[field]),
                            f"native event {field} is missing")
                self.events.append({**event, "player_generation": generation})
                self.last_sequence[generation] = seq
                self.last_time[generation] = event_at
        self.generation = generation
        self.rows.append(row)

    def playback(self, key):
        return [event for event in self.events
                if (event["player_generation"], event["playback_id"]) == key]


def cycle_measurements(ledger, key, manifest, state):
    """Measure actual image assignments, independently of control/receipt latency."""
    segments = manifest["cycle"]["segments"]
    expected_total = manifest["cycle"]["total_ms"]
    events = ledger.playback(key)
    require(len(events) == len(segments) + 1 and
            [event["event"] for event in events] == ["frame"] * len(segments) + ["complete"],
            "full cycle requires every frame exactly once and one completion")
    frames, complete = events[:-1], events[-1]
    require([event["frame"] for event in frames] == list(range(len(segments))),
            "full cycle frame indices are incomplete or out of order")
    require(all(event["selection"] == CYCLE for event in frames), "cycle selection changed")
    require([event["image_key"] for event in frames] == [segment["route"] for segment in segments],
            "native cycle routes differ from the verified timeline")
    require((complete["selection"], complete["frame"], complete["image_key"]) ==
            ("待机", 0, "portrait"), "completion must restore the neutral portrait")
    settled(state, NEUTRAL)
    first_at = frames[0]["at_ms"]
    measured = []
    expected_boundary = 0
    for index, segment in enumerate(segments):
        duration = events[index + 1]["at_ms"] - frames[index]["at_ms"]
        configured = segment["duration_ms"]
        require(configured - HOLD_EARLY_MS <= duration <= configured + HOLD_LATE_MS,
                f"frame {index} hold: configured {configured} ms, observed {duration:.3f} ms")
        boundary = frames[index]["at_ms"] - first_at
        require(expected_boundary - TOTAL_EARLY_MS <= boundary <= expected_boundary + TOTAL_LATE_MS,
                f"frame {index} boundary exceeds the scheduling tolerance")
        measured.append({"frame": index, "pose": segment["pose"], "phase": segment["phase"],
                         "route": segment["route"], "configured_ms": configured,
                         "measured_ms": round(duration, 3),
                         "configured_boundary_ms": expected_boundary,
                         "measured_boundary_ms": round(boundary, 3)})
        expected_boundary += configured
    total = complete["at_ms"] - first_at
    require(expected_total - TOTAL_EARLY_MS <= total <= expected_total + TOTAL_LATE_MS,
            f"cycle total: configured {expected_total} ms, observed {total:.3f} ms")
    return {"evidence": "native_image_assignment", "player_generation": key[0], "playback_id": key[1],
            "configured_ms": expected_total, "measured_ms": round(total, 3), "segments": measured,
            "hold_tolerance_ms": {"early": HOLD_EARLY_MS, "late": HOLD_LATE_MS},
            "total_tolerance_ms": {"early": TOTAL_EARLY_MS, "late": TOTAL_LATE_MS}}


def cancelled_measurements(ledger, key, manifest, observed_at):
    """Reject stale callbacks even after later controls or a player replacement."""
    events = ledger.playback(key)
    require(len(events) >= 2 and events[-1]["event"] == "cancel" and
            all(event["event"] == "frame" for event in events[:-1]),
            "cancelled cycle must end with one cancellation and no later assignments")
    frames, cancel = events[:-1], events[-1]
    segments = manifest["cycle"]["segments"]
    require(len(frames) <= len(segments) and
            [event["frame"] for event in frames] == list(range(len(frames))) and
            all(event["selection"] == CYCLE for event in frames),
            "cancelled cycle must contain an ordered frame prefix")
    require([event["image_key"] for event in frames] ==
            [segment["route"] for segment in segments[:len(frames)]],
            "cancelled cycle assigned an unexpected source image")
    require((cancel["selection"], cancel["frame"], cancel["image_key"]) ==
            (CYCLE, frames[-1]["frame"], frames[-1]["image_key"]),
            "cancellation must identify the actual last assigned frame")
    observed = milliseconds(observed_at, "observed_at") - frames[0]["at_ms"]
    require(observed >= manifest["cycle"]["total_ms"],
            "cancellation observation ended before the original cycle deadline")
    return {"player_generation": key[0], "playback_id": key[1], "assigned_frames": len(frames),
            "cancelled_frame": cancel["frame"], "cancelled_pose": segments[cancel["frame"]]["pose"],
            "cancelled_after_ms": round(cancel["at_ms"] - frames[0]["at_ms"], 3),
            "observed_after_start_ms": round(observed, 3), "stale_events": 0}


def png_dimensions(data):
    require(data.startswith(b"\x89PNG\r\n\x1a\n"), "snapshot is not a PNG")
    offset, dimensions, ended, compressed = 8, None, False, bytearray()
    while offset < len(data):
        require(offset + 12 <= len(data), "truncated PNG chunk")
        length = struct.unpack_from(">I", data, offset)[0]
        kind = data[offset + 4:offset + 8]
        end = offset + 12 + length
        require(end <= len(data), "truncated PNG payload")
        payload = data[offset + 8:offset + 8 + length]
        checksum = struct.unpack_from(">I", data, offset + 8 + length)[0]
        require(zlib.crc32(kind + payload) == checksum, "PNG chunk CRC differs")
        if offset == 8:
            require(kind == b"IHDR" and length == 13, "PNG must start with its IHDR")
            dimensions = struct.unpack_from(">II", payload)
            depth, color, compression, filtering, interlace = struct.unpack_from(">BBBBB", payload, 8)
            require(depth == 8 and color in (0, 2, 3, 4, 6) and compression == filtering == interlace == 0,
                    "snapshot must use a noninterlaced 8-bit PNG raster")
        if kind == b"IDAT":
            compressed.extend(payload)
        if kind == b"IEND":
            require(length == 0 and end == len(data), "PNG has data after IEND")
            ended = True
        offset = end
    require(ended and dimensions, "incomplete PNG")
    require(compressed, "snapshot PNG has no image data")
    width, height = dimensions
    require(0 < width <= 372 and 0 < height <= 496, "snapshot PNG dimensions exceed the review viewport")
    stride = width * {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color] + 1
    expected = stride * height
    decoder = zlib.decompressobj()
    try:
        pixels = decoder.decompress(compressed, expected + 1)
    except zlib.error as exc:
        raise ValueError("snapshot PNG image data cannot be decoded") from exc
    require(len(pixels) == expected and decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail,
            "snapshot PNG image data is truncated or exceeds the declared dimensions")
    require(all(pixels[offset] <= 4 for offset in range(0, expected, stride)), "invalid PNG row filter")
    return dimensions


def rss_sample(pid, label):
    """Measure only a static checkpoint; RSS is recorded without a guessed limit."""
    sample = {"checkpoint": label, "sampled_at": datetime.now(timezone.utc).isoformat(),
              "source": "ps_rss", "unit": "KiB", "status": "not_measured"}
    try:
        result = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)],
                                text=True, capture_output=True, timeout=3)
        value = result.stdout.strip()
        if result.returncode != 0 or not value.isdecimal() or int(value) <= 0:
            sample["reason"] = "ps_did_not_return_one_positive_rss_value"
        else:
            sample.update(status="measured", value=int(value))
    except (OSError, subprocess.TimeoutExpired):
        sample["reason"] = "ps_unavailable_or_timed_out"
    return sample


def snapshot_receipt(ack, directory, label):
    files = ack.get("files")
    require(isinstance(files, list) and len(files) == 4, "snapshot needs four background/density PNGs")
    observed = set()
    for item in files:
        scale, background = item.get("render_scale"), item.get("background")
        require(type(scale) is int and scale in (1, 2) and background in ("light", "dark"),
                "unexpected snapshot density or background")
        require(item.get("render_scale_kind") == "offscreen_render_scale", "density provenance is missing")
        require((scale, background) not in observed, "duplicated snapshot scenario")
        observed.add((scale, background))
        relative = Path(item.get("file", ""))
        require(not relative.is_absolute() and ".." not in relative.parts and relative.name,
                "snapshot path must be relative to the native evidence directory")
        path = (directory / relative).resolve()
        require(path.is_relative_to(directory.resolve()), "snapshot resolves outside evidence directory")
        data = path.read_bytes()
        require(len(data) == item.get("bytes") and hashlib.sha256(data).hexdigest() == item.get("sha256"),
                "snapshot file size or digest differs from the native receipt")
        require(png_dimensions(data) == (186 * scale, 248 * scale) ==
                (item.get("width_px"), item.get("height_px")), "snapshot dimensions differ")
    paired = json.loads((directory / f"{label}.json").read_text())
    require(paired.get("files") == files and paired.get("state") == ack.get("state"),
            "snapshot PNG receipt and paired native state differ")
    return files


class NativeSession:
    """Read native output continuously; never block its timers on screenshots."""

    def __init__(self, command, directory):
        self.directory = directory
        directory.mkdir(mode=0o700)
        self.ledger = TraceLedger()
        self.condition = threading.Condition()
        self.error = None
        self.eof = False
        self.request_number = 0
        self.last_start_host = 0
        # Keep the native directory empty until AppKit reserves its journal.
        self.stderr = (directory.parent / f"{directory.name}-stderr.log").open("w")
        self.requests = (directory.parent / f"{directory.name}-requests.ndjson").open("w")
        self.stdout = (directory.parent / f"{directory.name}-stdout.ndjson").open("w")
        env = dict(os.environ)
        # Per-frame capture performs drawing on the timing thread. This driver
        # only captures explicitly requested static states outside the timed run.
        env.pop("AETHERIA_WORKSHOP_CAPTURE", None)
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=self.stderr, text=True, bufsize=1,
                                            start_new_session=True, env=env)
        except BaseException:
            for stream in (self.stderr, self.requests, self.stdout):
                stream.close()
            raise
        self.reader = threading.Thread(target=self._read, name="qiguang-native-output", daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for line in self.process.stdout:
                require(len(line) <= 1024 * 1024, "oversized native NDJSON row")
                row = json.loads(line)
                with self.condition:
                    self.stdout.write(line)
                    self.stdout.flush()
                    self.ledger.append(row)
                    self.condition.notify_all()
        except Exception as exc:
            with self.condition:
                self.error = exc
                self.condition.notify_all()
        finally:
            with self.condition:
                self.eof = True
                self.condition.notify_all()

    def wait(self, predicate, *, after=0, timeout=12):
        deadline = time.monotonic() + timeout
        with self.condition:
            while True:
                if self.error:
                    raise self.error
                for row in self.ledger.rows[after:]:
                    if predicate(row):
                        return row
                if self.eof:
                    raise RuntimeError(f"native process ended before the requested evidence (exit {self.process.poll()})")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("native evidence deadline expired")
                self.condition.wait(min(remaining, 0.5))

    def request(self, op, *, ok=True, **fields):
        self.request_number += 1
        request = {"request_id": f"request-{self.request_number}", "op": op, **fields}
        self.requests.write(json.dumps(request, ensure_ascii=False) + "\n")
        self.requests.flush()
        with self.condition:
            after = len(self.ledger.rows)
        self.process.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
        self.process.stdin.flush()
        ack = self.wait(lambda row: row.get("kind") == "ack" and
                        row.get("request_id") == request["request_id"], after=after)
        require(ack.get("op") == op and ack.get("ok") is ok,
                f"unexpected native acknowledgement for {op}: {ack.get('error', ack.get('ok'))}")
        return ack

    def watch(self, seconds):
        deadline = time.monotonic() + max(0, seconds)
        with self.condition:
            while time.monotonic() < deadline:
                if self.error:
                    raise self.error
                require(not self.eof, "native process exited during the observation window")
                self.condition.wait(min(deadline - time.monotonic(), 0.5))

    def start_at(self, frame=0):
        with self.condition:
            after = len(self.ledger.rows)
        self.last_start_host = time.monotonic()
        ack = self.request("play")
        require(ack["state"]["player"]["playing"] is True, "cycle did not start; motion is unavailable")
        row = self.wait(lambda row: row.get("kind") == "trace" and any(
            event["event"] == "frame" and event["selection"] == CYCLE and event["frame"] == frame
            for event in row["events"]), after=after)
        event = next(event for event in row["events"] if event["event"] == "frame" and
                     event["selection"] == CYCLE and event["frame"] == frame)
        return row["player_generation"], event["playback_id"]

    def quiet(self, route, digest=None):
        self.watch(0.18)
        ack = self.request("state")
        actual = settled(ack["state"], route)
        require(digest is None or actual == digest, "static image changed after its control was released")
        return ack

    def quit(self, *, eof=False):
        if eof:
            self.process.stdin.close()
        else:
            self.request("quit")
        last = self.wait(lambda row: row.get("kind") == "shutdown")
        require(last.get("reason") == ("eof" if eof else "quit"), "unexpected native shutdown reason")
        require(last.get("active_timers") == 0 and last.get("trace_timer_active") is False and
                last.get("asset_routes") == 0 and last.get("cached_images") == 0,
                "native shutdown did not release timers and image sources")
        require(self.process.wait(timeout=8) == 0, "native sample exited unsuccessfully")
        self.reader.join(timeout=2)
        require(not self.reader.is_alive() and self.error is None, "native output did not close cleanly")
        try:
            os.killpg(self.process.pid, 0)
        except ProcessLookupError:
            pass
        else:
            raise ValueError("native process group has a surviving process")
        journal = [json.loads(line) for line in (self.directory / "session.ndjson").read_text().splitlines()]
        require(journal == self.ledger.rows, "native journal and received NDJSON differ")
        return {"reason": last["reason"], "exit_code": self.process.returncode, "active_timers": 0,
                "trace_timer_active": False, "surviving_processes": 0,
                "messages": len(self.ledger.rows), "events": len(self.ledger.events),
                "trace_dropped": 0, "journal_matches_stdout": True}

    def close(self):
        # The group may outlive its leader. Clean it even after quit() detected
        # an orphan, rather than checking only the leader's return code.
        try:
            os.killpg(self.process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        if self.process.poll() is None:
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.process.wait(timeout=2)
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.reader.join(timeout=2)
        for stream in (self.process.stdin, self.process.stdout, self.stderr, self.requests, self.stdout):
            if stream is not None and not stream.closed:
                stream.close()


def prepare_output(value):
    path = Path(value).expanduser()
    require(path.is_absolute(), "--output must be an absolute path")
    require(not path.is_symlink(), "--output must not be a symlink")
    path = path.resolve()
    require(not path.is_relative_to(REPOSITORY), "native evidence must be outside the repository")
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    return path


def invalid_bundle(sample, manifest, output):
    """Copy verified inputs without changing them, then corrupt only the receipt."""
    destination = output / "invalid-sample"
    destination.mkdir(mode=0o700)
    for relative in {item["path"] for item in manifest["assets"].values()}:
        source, target = sample.parent / relative, destination / relative
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.link(source, target)
        except OSError:
            shutil.copyfile(source, target)
    invalid = deepcopy(manifest)
    invalid["assets"][NEUTRAL]["sha256"] = "0" * 64
    path = destination / "sample.json"
    path.write_text(json.dumps(invalid, indent=2) + "\n")
    return path


def native_command(binary, sample, directory, fixture=None):
    command = [str(binary), str(sample), str(directory), "--automation"]
    if fixture is not None:
        command.extend(("--fixture-system-reduce-motion", fixture))
    return command


def exercise(binary, sample, manifest, output, summary):
    directory = output / "native"
    fixture = "off" if manifest["input_kind"] == "synthetic" else None
    session = NativeSession(native_command(binary, sample, directory, fixture), directory)
    summary["resources"] = {"cache_unit": "WorkshopPlayer route entries", "cache_limit": 43,
                            "asset_routes": 43, "unique_png": 42, "rss_samples": []}
    try:
        ready = session.wait(lambda row: row.get("kind") == "ready")
        summary["initial_state"] = ready["state"]
        baseline = settled(ready["state"], NEUTRAL)
        summary["resources"]["rss_samples"].append(rss_sample(session.process.pid, "initial-neutral"))
        require(ready["state"].get("asset_routes") == 43 and ready["state"].get("unique_png") == 42,
                "native input inventory differs from the prepared sample")
        require(ready["state"].get("manifest_sha256") == hashlib.sha256(sample.read_bytes()).hexdigest(),
                "native runtime loaded a different sample manifest")
        summary["static_states"] = []
        states = [("neutral", None, None)] + [(f"{form}-{expression}", form, expression)
                  for form in ("full", "half") for expression in (f"E{index:02}" for index in range(1, 9))]
        for label, form, expression in states:
            route = NEUTRAL if form is None else f"{form}/{expression}"
            ack = ready if form is None else session.request("select", form=form, expression=expression)
            digest = settled(ack["state"], route)
            if route == NEUTRAL:
                require(digest == baseline, "neutral expression differs from the initial C03 image")
            capture = session.request("snapshot", label=label)
            files = snapshot_receipt(capture, directory, label)
            summary["static_states"].append({"label": label, "route": route, "image_digest": digest,
                                            "source_sha256": manifest["assets"][route]["sha256"],
                                            "files": files})
        if fixture is not None:
            require(len({row["image_digest"] for row in summary["static_states"][1:]}) == 16,
                    "distinct synthetic expression routes rendered duplicate images")
        motion_state = session.request("state")["state"]
        if motion_state.get("reduced_motion") is not False:
            fallback = session.request("play")
            require(settled(fallback["state"], NEUTRAL) == baseline,
                    "actual reduced-motion policy did not fall back to C03")
            session.quiet(NEUTRAL, baseline)
            summary["system_reduced_policy"] = {"input": motion_state.get("system_motion_input"),
                "static_expressions": 16, "play_fallback": NEUTRAL}
            summary["full_cycle"] = {"status": "not_run", "reason": "system_reduced_motion"}
            summary["shutdown"] = session.quit()
            raise ValueError("system reduced motion is active; static and fallback checks passed, full motion remains unverified")
        session.request("stop")
        key = session.start_at()
        session.wait(lambda row: row.get("kind") == "trace" and row["player_generation"] == key[0]
                     and any(event["event"] == "complete" and event["playback_id"] == key[1]
                             for event in row["events"]), timeout=12)
        final = session.quiet(NEUTRAL, baseline)
        summary["full_cycle"] = cycle_measurements(session.ledger, key, manifest, final["state"])
        summary["resources"]["rss_samples"].append(rss_sample(session.process.pid, "after-full-cycle-neutral"))

        cancellations = []
        summary["controls"] = []
        for control, frame in (("stop", 8), ("select", 16), ("hide", 1), ("reduce", 30)):
            key = session.start_at(frame)
            if control == "stop":
                denied = session.request("snapshot", ok=False, label="playing-must-not-capture")
                require(denied["state"]["player"]["playing"] is True,
                        "refused snapshot unexpectedly stopped playback")
                require(not list(directory.glob("playing-must-not-capture*")),
                        "playing snapshot refusal wrote image evidence")
                ack, route = session.request("stop"), NEUTRAL
            elif control == "select":
                ack, route = session.request("select", form="half", expression="E08"), "half/E08"
            else:
                ack, route = session.request(control, value=True), NEUTRAL
            digest = settled(ack["state"], route)
            events = session.ledger.playback(key)
            require(events and events[-1]["event"] == "cancel", f"{control} did not cancel playback")
            actual_frame = events[-1]["frame"]
            require(actual_frame == frame, f"{control} missed its selected frame {frame}; actual {actual_frame}")
            record = {"control": control, "requested_frame": frame, "actual_frame": actual_frame,
                      "route": route, "image_digest": digest}
            if control in ("hide", "reduce"):
                flag = "hidden" if control == "hide" else "reduced_motion"
                require(ack["state"].get(flag) is True, f"{control} did not become active")
                if control == "reduce":
                    selected = session.request("select", form="full", expression="E03")
                    settled(selected["state"], "full/E03")
                    fallback = session.request("play")
                    require(settled(fallback["state"], NEUTRAL) == baseline,
                            "reduced-motion playback did not fall back to C03")
                    record["static_expression_while_reduced"] = "full/E03"
                else:
                    hidden_play = session.request("play")
                    require(settled(hidden_play["state"], NEUTRAL) == baseline,
                            "hidden playback did not stay neutral")
                released = session.request(control, value=False)
                require(released["state"].get(flag) is False, f"{control} did not release")
                digest = settled(released["state"], NEUTRAL)
            session.quiet(route, digest)
            cancellations.append((key, record))
            summary["controls"].append(record)

        confirmed = session.request("select", form="full", expression="E07")
        bad_sample = invalid_bundle(sample, manifest, output)
        before = len(session.ledger.events)
        rejected = session.request("reload", ok=False, sample=str(bad_sample))
        for field in ("route", "image_digest", "manifest_sha256", "player_generation"):
            require(rejected["state"][field] == confirmed["state"][field],
                    f"failed reload changed confirmed {field}")
        settled(rejected["state"], "full/E07")
        require(len(session.ledger.events) == before, "failed reload assigned or cancelled an image")
        summary["failed_reload"] = {"confirmed_route": "full/E07", "image_preserved": True,
                                    "generation_preserved": True, "trace_unchanged": True}
        key = session.start_at(2)
        restored = session.request("reload", sample=str(sample))
        require(restored["state"]["player_generation"] == key[0] + 1,
                "successful reload did not replace the player generation")
        require(settled(restored["state"], NEUTRAL) == baseline, "reload did not restore neutral C03")
        reload_record = {"control": "reload", "requested_frame": 2, "route": NEUTRAL}
        cancellations.append((key, reload_record))
        summary["controls"].append(reload_record)
        # Observe beyond ALL interrupted clips' original deadline, while retaining
        # each generation's real trace. This catches callbacks from old players.
        remaining = session.last_start_host + manifest["cycle"]["total_ms"] / 1000 + 0.35 - time.monotonic()
        session.watch(remaining)
        observed = session.request("state")
        require(settled(observed["state"], NEUTRAL) == baseline, "idle changed during cancellation observation")
        for cancelled, record in cancellations:
            record.update(cancelled_measurements(session.ledger, cancelled, manifest, observed["at_ms"]))
        summary["shutdown"] = session.quit()
    finally:
        session.close()
        summary["resources"]["peak_by_generation"] = list(session.ledger.resources.values())

    if fixture is not None:
        reduced_directory = output / "system-reduced-fixture"
        reduced = NativeSession(native_command(binary, sample, reduced_directory, "on"), reduced_directory)
        try:
            ready = reduced.wait(lambda row: row.get("kind") == "ready")
            require(ready["state"].get("system_reduced_motion") is True and
                    ready["state"].get("user_reduced_motion") is False,
                    "system reduction fixture did not exercise its own input")
            static = reduced.request("select", form="half", expression="E06")
            settled(static["state"], "half/E06")
            reduced.request("reduce", value=False)
            fallback = reduced.request("play")
            settled(fallback["state"], NEUTRAL)
            reduced.quiet(NEUTRAL)
            summary["system_reduced_fixture"] = {"input": "synthetic_override",
                "actual_system_reduce_motion": ready["state"].get("actual_system_reduce_motion"),
                "effective_system_reduce_motion": True, "static_expression": "half/E06",
                "fallback": NEUTRAL, "shutdown": reduced.quit(eof=True)}
            summary["system_reduced_fixture"]["peak_by_generation"] = list(reduced.ledger.resources.values())
        finally:
            reduced.close()


def checkout():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=REPOSITORY, text=True).strip()
    return {"head": git("rev-parse", "HEAD"),
            "dirty": bool(git("status", "--porcelain", "--untracked-files=normal"))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--synthetic", action="store_true", help="generate explicitly labelled synthetic PNG fixtures")
    inputs.add_argument("--sample", type=Path, help="verified original sample.json prepared outside the checkout")
    parser.add_argument("--output", required=True, type=Path, help="new absolute evidence directory outside the checkout")
    parser.add_argument("--binary", type=Path, help="use an existing instrumentation executable instead of compiling")
    args = parser.parse_args(argv)
    output = prepare_output(args.output)
    started = time.monotonic()
    summary = {"schema": "qiguang-native-acceptance/v1", "status": "running", "checkout": checkout(),
               "platform": platform.platform(), "python": platform.python_version(),
               "started_at": datetime.now(timezone.utc).isoformat(),
               "input_kind": "synthetic" if args.synthetic else "original",
               "scope": "Actual WorkshopPlayer assignments and PortraitView offscreen rendering",
               "full_residency": False, "human_original_review": "not_performed_by_driver",
               "physical_2x_display": "not_tested", "iphone": "not_tested"}
    exit_code = 1
    try:
        require(sys.platform == "darwin", "AppKit execution requires macOS; native checks were not run")
        from pet.qiguang_sample import prepare_sample, verify_sample
        sample = prepare_sample(output / "sample", synthetic=True) if args.synthetic else args.sample.expanduser().resolve()
        manifest = verify_sample(sample)
        require(manifest["input_kind"] == summary["input_kind"], "--sample requires original input; fixtures use --synthetic")
        summary["manifest_sha256"] = hashlib.sha256(sample.read_bytes()).hexdigest()
        summary["sample_source_commit"] = manifest["source_commit"]
        summary["asset_routes"] = len(manifest["assets"])
        summary["unique_png"] = len({item["sha256"] for item in manifest["assets"].values()})
        build_directory = output / "build"
        binary = args.binary.expanduser().resolve() if args.binary else build_directory / "qiguang-native-sample"
        if not args.binary:
            with (output / "build.log").open("w") as log:
                subprocess.run(["sh", str(AVATAR / "pet/build_qiguang_native_sample.sh"), str(build_directory)],
                               stdout=log, stderr=subprocess.STDOUT, check=True)
        summary["binary"] = {"sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
                             "prebuilt": args.binary is not None}
        exercise(binary, sample, manifest, output, summary)
        summary["status"] = "passed"
        exit_code = 0
    except Exception as exc:
        summary["status"] = "not_run" if sys.platform != "darwin" else "failed"
        summary["error"] = {"type": type(exc).__name__, "message": str(exc)}
        print(f"Qiguang native acceptance: {summary['status']}: {exc}", file=sys.stderr)
    finally:
        summary["finished_at"] = datetime.now(timezone.utc).isoformat()
        summary["elapsed_s"] = round(time.monotonic() - started, 3)
        summary["final_checkout"] = checkout()
        summary["clean_commit"] = summary["checkout"] == summary["final_checkout"] and not summary["checkout"]["dirty"]
        (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(f"Qiguang native evidence: {output / 'summary.json'}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
