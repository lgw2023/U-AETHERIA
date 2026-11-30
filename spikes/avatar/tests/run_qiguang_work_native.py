#!/usr/bin/env python3
"""Run the four-source work-closing sample through its actual AppKit process.

The transport, snapshot validator and process cleanup are reused from the
accepted W06 driver. This profile has its own four-route trace assertions,
completion/Stop policy, timing limits and controls. Portable assertion tests
do not count as native execution or original-art visual acceptance.
"""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

from run_qiguang_native import (AVATAR, NativeSession, TraceLedger, checkout,
    integer, milliseconds, native_command, prepare_output, require, rss_sample,
    settled, snapshot_receipt)
from pet import qiguang_joined_work_sample as joined_sample, qiguang_work_sample as closing_sample
from pet.qiguang_work_sample import SCHEMA

CLIP = "work-close"
POSES = ("WP01", "WP04", "WP05", "WP03")
ROUTES = tuple("work/" + pose for pose in POSES)
ENTRY, FINAL = ROUTES[0], ROUTES[-1]
HOLD_EARLY_MS, HOLD_LATE_MS = 15, 100
TOTAL_EARLY_MS, TOTAL_LATE_MS = 30, 150


class WorkTraceLedger(TraceLedger):
    """Keep the common sequence checks and enforce this profile's cache limit."""

    cache_limit = 4

    def append(self, row):
        if isinstance(row, dict) and row.get("kind") == "trace":
            require(integer(row.get("cached_images"), "cached_images") <= self.cache_limit,
                    "work sample exceeds its registered route count")
        super().append(row)


def runtime_binding(state, manifest, summary):
    require(manifest["source_commit"] == summary["checkout"]["head"],
            "sample was prepared from a different checkout; prepare it again on this tested head")
    require(state.get("manifest_sha256") == summary["manifest_sha256"],
            "native runtime loaded a different work manifest")
    require(state.get("source_commit") == manifest["source_commit"] and
            state.get("sample_schema") == manifest["schema"] in (SCHEMA, joined_sample.SCHEMA) and
            state.get("input_kind") == manifest["input_kind"] == summary["input_kind"] and
            state.get("build_source_commit") == summary["checkout"]["head"] and
            state.get("build_source_dirty") is False,
            "native executable or manifest is not bound to the clean tested checkout")


def bound_state(state, manifest, route, *, static=True):
    require(isinstance(state, dict), "native work state must be an object")
    require(route in manifest["assets"] and state.get("route") == route,
            "native state selected an unexpected work route")
    asset = manifest["assets"][route]
    require(state.get("asset_routes") == state.get("unique_png") == len(manifest["assets"]),
            "native work inventory differs from the verified manifest")
    require(state.get("viewport_pt") == [186, 248], "native viewport must retain 186x248 logical points")
    require(state.get("source_sha256") == asset["sha256"] and
            state.get("source_size_px") == [asset["width"], asset["height"]],
            "native route source identity differs from the verified manifest")
    require(state.get("sequence") == manifest["sequence"], "native sequence metadata differs")
    require(state.get("control_policy") == manifest["control_policy"] and
            state.get("pause_resume_supported") is False, "native control capabilities differ")
    return settled(state, route) if static else state.get("image_digest")


def closing_measurements(ledger, key, manifest, state, expected_digest):
    """Use native image-assignment times, including the complete closed hold."""
    segments = manifest["sequence"]["segments"]
    joined = manifest["schema"] == joined_sample.SCHEMA
    poses = joined_sample.POSES if joined else POSES
    durations = joined_sample.DURATIONS if joined else (240, 240, 180, 540)
    routes = ["work/" + p for p in poses]
    total_ms = sum(durations)
    final = manifest["control_policy"]["complete"]
    clip = joined_sample.CLIP if joined else CLIP
    require([segment["route"] for segment in segments] == routes and
            [segment["duration_ms"] for segment in segments] == list(durations) and
            manifest["sequence"]["total_ms"] == total_ms, "unexpected native work timeline")
    events = ledger.playback(key)
    require([event["event"] for event in events] == ["frame"] * len(poses) + ["complete"],
            "expected every assignment followed by exactly one completion")
    frames, complete = events[:-1], events[-1]
    require([event["frame"] for event in frames] == list(range(len(poses))) and
            all(event["selection"] == clip for event in frames), "unexpected frame order or selection")
    require([event["image_key"] for event in frames] == routes, "unexpected assigned image")
    # This is the unchanged player's actual completion event. The independent
    # sample initializes its internal portrait to WP03 and reports that alias.
    require((complete["selection"], complete["frame"], complete["image_key"]) == ("待机", 0, "portrait"),
            "native completion event does not match the player's portrait path")
    require(bound_state(state, manifest, final) == expected_digest,
            "natural completion did not retain the rendered final endpoint")
    first = frames[0]["at_ms"]
    measured = []
    boundary = 0
    for index, segment in enumerate(segments):
        hold = events[index + 1]["at_ms"] - frames[index]["at_ms"]
        configured = segment["duration_ms"]
        require(configured - HOLD_EARLY_MS <= hold <= configured + HOLD_LATE_MS,
                f"work frame {index} hold: configured {configured} ms, observed {hold:.3f} ms")
        observed_boundary = frames[index]["at_ms"] - first
        require(boundary - TOTAL_EARLY_MS <= observed_boundary <= boundary + TOTAL_LATE_MS,
                f"work frame {index} boundary exceeded the timing allowance")
        measured.append({"frame": index, "pose": segment["pose"], "route": segment["route"],
            "assigned_at_ms": frames[index]["at_ms"], "source_sha256": manifest["assets"][segment["route"]]["sha256"],
            "phase": segment["phase"], "configured_ms": configured, "measured_ms": round(hold, 3),
            "configured_boundary_ms": boundary, "measured_boundary_ms": round(observed_boundary, 3)})
        boundary += configured
    total = complete["at_ms"] - first
    require(total_ms - TOTAL_EARLY_MS <= total <= total_ms + TOTAL_LATE_MS,
            f"work closing total: configured {total_ms} ms, observed {total:.3f} ms")
    return {"evidence": "native_image_assignment", "player_generation": key[0], "playback_id": key[1],
        "configured_ms": total_ms, "measured_ms": round(total, 3), "segments": measured,
        "completion_at_ms": complete["at_ms"], "completion_internal_alias": "portrait", "completion_route": final,
        "hold_tolerance_ms": {"early": HOLD_EARLY_MS, "late": HOLD_LATE_MS},
        "total_tolerance_ms": {"early": TOTAL_EARLY_MS, "late": TOTAL_LATE_MS}}


def cancelled_measurements(ledger, key, manifest, observed_at):
    segments = manifest["sequence"]["segments"]
    routes = [s["route"] for s in segments]
    clip = manifest["sequence"]["id"]
    events = ledger.playback(key)
    require(len(events) >= 2 and events[-1]["event"] == "cancel" and
            all(event["event"] == "frame" for event in events[:-1]),
            "cancelled work closing must end with one cancel and no later assignment")
    frames, cancel = events[:-1], events[-1]
    require(1 <= len(frames) <= len(segments) and [event["frame"] for event in frames] == list(range(len(frames))) and
            all(event["selection"] == clip for event in frames), "cancelled work frames are not an ordered prefix")
    require([event["image_key"] for event in frames] == routes[:len(frames)],
            "cancelled work closing substituted a source")
    require((cancel["selection"], cancel["frame"], cancel["image_key"]) ==
            (clip, frames[-1]["frame"], frames[-1]["image_key"]), "cancel does not identify its last assigned frame")
    observed = milliseconds(observed_at, "observed_at") - frames[0]["at_ms"]
    require(observed >= manifest["sequence"]["total_ms"], "cancel observation ended before the old deadline")
    return {"player_generation": key[0], "playback_id": key[1], "assigned_frames": len(frames),
        "cancelled_frame": cancel["frame"], "cancelled_pose": segments[cancel["frame"]]["pose"],
        "cancelled_after_ms": round(cancel["at_ms"] - frames[0]["at_ms"], 3),
        "observed_after_start_ms": round(observed, 3), "stale_events": 0}


def snapshots_equal(baseline, actual):
    """Exact PNG-byte identity implies equal decoded pixels, without resampling."""
    def signatures(files):
        require(isinstance(files, list) and len(files) == 4, "snapshot comparison requires four files")
        result = {}
        for item in files:
            key = (item.get("render_scale"), item.get("background"))
            require(key not in result, "duplicate snapshot comparison condition")
            result[key] = (item.get("bytes"), item.get("sha256"), item.get("width_px"), item.get("height_px"))
        require(set(result) == {(scale, background) for scale in (1, 2) for background in ("light", "dark")},
                "snapshot comparison conditions differ")
        return result
    require(signatures(baseline) == signatures(actual), "Stop snapshot PNG bytes differ from the entry baseline")
    return {"comparison": "exact_png_bytes", "equal_files": 4, "total_files": 4,
            "decoded_pixel_equality": "implied_by_identical_PNG_bytes"}


class WorkSession(NativeSession):
    def __init__(self, command, directory, *, clip=CLIP, count=4):
        self.clip, self.route_count = clip, count
        super().__init__(command, directory)

    def _read(self):
        # The inherited constructor starts this method only after its condition
        # exists. Replace the empty ledger before reading any child output.
        with self.condition:
            self.ledger = WorkTraceLedger()
            self.ledger.cache_limit = self.route_count
        super()._read()

    def visible(self, timeout=4):
        deadline = time.monotonic() + timeout
        while True:
            state = self.request("state")["state"]
            if state.get("window_visible") is True and state.get("occlusion_visible") is True and state.get("hidden") is False:
                return state
            require(time.monotonic() < deadline, "the sample's own AppKit window is not visible/unoccluded; playback was not started")
            self.watch(0.1)

    def start_at(self, frame=0):
        require(type(frame) is int and 0 <= frame < self.route_count, "frame outside the selected work profile")
        state = self.visible()
        require(state.get("reduced_motion") is False, "reduced motion is active; dynamic playback remains unverified")
        with self.condition:
            after = len(self.ledger.rows)
        self.last_start_host = time.monotonic()
        ack = self.request("play")
        require(ack["state"]["player"]["playing"] is True, "work closing did not start")
        row = self.wait(lambda row: row.get("kind") == "trace" and any(
            event["event"] == "frame" and event["selection"] == self.clip and event["frame"] == frame
            for event in row["events"]), after=after, timeout=5)
        event = next(event for event in row["events"] if event["event"] == "frame" and
                     event["selection"] == self.clip and event["frame"] == frame)
        return row["player_generation"], event["playback_id"]

    def close_window(self):
        self.request("close-window")
        last = self.wait(lambda row: row.get("kind") == "shutdown")
        require(last.get("reason") == "window-close", "actual window close callback was not observed")
        require(last.get("active_timers") == 0 and last.get("trace_timer_active") is False and
                last.get("asset_routes") == 0 and last.get("cached_images") == 0,
                "window close left native resources alive")
        require(self.process.wait(timeout=8) == 0, "window close exit was unsuccessful")
        self.reader.join(timeout=2)
        require(not self.reader.is_alive() and self.error is None, "window close output did not finish")
        try:
            os.killpg(self.process.pid, 0)
        except ProcessLookupError:
            pass
        else:
            raise ValueError("window close left a surviving process group member")
        journal = [json.loads(line) for line in (self.directory / "session.ndjson").read_text().splitlines()]
        require(journal == self.ledger.rows, "window-close journal differs from received output")
        return {"reason": "window-close", "input": "programmatic_native_window_close",
                "exit_code": 0, "active_timers": 0, "trace_timer_active": False,
                "asset_routes": 0, "cached_images": 0, "surviving_processes": 0,
                "journal_matches_stdout": True}


def invalid_bundle(sample, manifest, output):
    destination = output / "invalid-sample"
    destination.mkdir(mode=0o700)
    for item in manifest["assets"].values():
        target = destination / item["path"]
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(sample.parent / item["path"], target)
    invalid = deepcopy(manifest)
    invalid["assets"][manifest["sequence"]["segments"][0]["route"]]["sha256"] = "0" * 64
    path = destination / "sample.json"
    path.write_text(json.dumps(invalid, indent=2) + "\n")
    return path


def exercise(binary, sample, manifest, output, summary):
    sequence = manifest["sequence"]
    clip = sequence["id"]
    joined = clip == joined_sample.CLIP
    poses = tuple(segment["pose"] for segment in sequence["segments"])
    routes = tuple(segment["route"] for segment in sequence["segments"])
    entry, final_route = (manifest["control_policy"][k] for k in ("entry", "complete"))
    count = len(routes)

    def open_session(directory, fixture):
        return WorkSession(native_command(binary, sample, directory, fixture), directory, clip=clip, count=count)

    directory = output / "native"
    fixture = "off" if manifest["input_kind"] == "synthetic" else None
    session = open_session(directory, fixture)
    summary.update(resources={"cache_unit": "WorkshopPlayer route entries", "cache_limit": count,
                             "asset_routes": count, "unique_png": count, "rss_samples": []},
                   static_states=[], full_runs=[], controls=[], cleanup_sessions=[])
    cancellations = []
    try:
        ready = session.wait(lambda row: row.get("kind") == "ready")
        summary["initial_state"] = ready["state"]
        initial_route = final_route if ready["state"].get("reduced_motion") else entry
        bound_state(ready["state"], manifest, initial_route)
        runtime_binding(ready["state"], manifest, summary)
        session.visible()
        summary["resources"]["rss_samples"].append(rss_sample(session.process.pid, "initial-work-pose"))
        baselines = {}
        for pose, route in zip(poses, routes):
            selected = session.request("select", pose=pose)
            digest = bound_state(selected["state"], manifest, route)
            capture = session.request("snapshot", label="static-" + pose)
            files = snapshot_receipt(capture, directory, "static-" + pose)
            baselines[route] = {"image_digest": digest, "files": files}
            summary["static_states"].append({"pose": pose, "route": route, "image_digest": digest,
                "source_sha256": manifest["assets"][route]["sha256"], "files": files,
                "paired_state": "native/static-" + pose + ".json"})
        require(len({item["image_digest"] for item in baselines.values()}) == count,
                "distinct work sources rendered duplicate native image digests")
        for op in ("pause", "resume"):
            rejected = session.request(op, ok=False)
            bound_state(rejected["state"], manifest, final_route)
        summary["unsupported_controls"] = ["pause", "resume"]
        if ready["state"].get("reduced_motion"):
            fallback = session.request("play")
            bound_state(fallback["state"], manifest, final_route)
            summary["motion_status"] = "not_run_actual_system_reduced_motion"
            summary["shutdown"] = session.quit()
            raise ValueError("actual system reduced motion is active; static/fallback passed, full work playback remains unverified")

        for run_number in (1, 2):
            key = session.start_at()
            session.wait(lambda row: row.get("kind") == "trace" and row["player_generation"] == key[0] and any(
                event["event"] == "complete" and event["playback_id"] == key[1] for event in row["events"]), timeout=5)
            final = session.quiet(final_route, baselines[final_route]["image_digest"])
            measured = closing_measurements(session.ledger, key, manifest, final["state"], baselines[final_route]["image_digest"])
            measured["run_number"] = run_number
            summary["full_runs"].append(measured)
        summary["resources"]["rss_samples"].append(rss_sample(session.process.pid, "after-two-full-runs"))
        static_stop = session.request("stop")
        require(bound_state(static_stop["state"], manifest, entry) == baselines[entry]["image_digest"],
                "Stop from a static closed pose did not restore the entry pose")
        summary["static_stop"] = {"from": final_route, "to": entry, "image_digest_matches": True}

        # Snapshot encoding occurs only after cancellation. No per-frame capture
        # runs while the 240/180 ms native holds are being measured.
        controls = {"stop": (1, 3, 9, 13), "select": (2, 4), "reduce": (3,), "hide": (5,)} if joined else {
            control: range(4) for control in ("stop", "select", "reduce", "hide")}
        for control, frames in controls.items():
            for frame in frames:
                record = {"control": control, "requested_frame": frame, "status": "running"}
                summary["controls"].append(record)
                key = session.start_at(frame)
                if control == "stop":
                    ack, route = session.request("stop"), entry
                elif control == "select":
                    pose = poses[(frame + 1) % count]
                    ack, route = session.request("select", pose=pose), "work/" + pose
                elif control == "reduce":
                    ack, route = session.request("reduce", value=True), final_route
                else:
                    ack, route = session.request("hide", value=True), routes[frame]
                    record["input"] = "native_window_order_out"
                digest = bound_state(ack["state"], manifest, route)
                events = session.ledger.playback(key)
                require(events and events[-1]["event"] == "cancel", "work control failed to cancel the old playback")
                actual_frame = events[-1]["frame"]
                record.update(actual_frame=actual_frame, route=route, image_digest=digest)
                require(actual_frame == frame, f"{control} missed work frame {frame}; actual frame was {actual_frame}")
                if control == "stop":
                    require(digest == baselines[entry]["image_digest"], "Stop image differs from WP01")
                    label = "stop-frame-" + str(frame)
                    capture = session.request("snapshot", label=label)
                    files = snapshot_receipt(capture, directory, label)
                    record.update(snapshot_files=files, snapshot_comparison=snapshots_equal(baselines[entry]["files"], files))
                if control in ("reduce", "hide"):
                    flag = "reduced_motion" if control == "reduce" else "hidden"
                    require(ack["state"].get(flag) is True, "native suspension flag did not become active")
                    released = session.request(control, value=False)
                    require(released["state"].get(flag) is False, "native suspension flag did not release")
                    require(bound_state(released["state"], manifest, route) == digest, "release changed the static pose")
                if joined:
                    session.watch(max(0, session.last_start_host + sequence["total_ms"] / 1000 + .15 - time.monotonic()))
                session.quiet(route, digest)
                cancellations.append((key, record))
                record["status"] = "passed"

        session.request("reduce", value=True)
        static = session.request("select", pose="WP04")
        require(bound_state(static["state"], manifest, routes[1]) == baselines[routes[1]]["image_digest"],
                "manual static pose failed under reduced motion")
        released = session.request("reduce", value=False)
        bound_state(released["state"], manifest, routes[1])
        session.quiet(routes[1], baselines[routes[1]]["image_digest"])
        session.request("reduce", value=True)
        blocked = session.request("play")
        bound_state(blocked["state"], manifest, final_route)
        session.request("reduce", value=False)
        session.quiet(final_route, baselines[final_route]["image_digest"])
        summary["manual_reduced_motion"] = {"static_route": routes[1], "blocked_play_fallback": final_route,
                                            "release_does_not_replay": True}

        confirmed = session.request("select", pose="WP05")
        bad_sample = invalid_bundle(sample, manifest, output)
        before = len(session.ledger.events)
        rejected = session.request("reload", ok=False, sample=str(bad_sample))
        for field in ("route", "image_digest", "manifest_sha256", "player_generation", "source_sha256"):
            require(rejected["state"][field] == confirmed["state"][field], "failed work reload changed " + field)
        require(len(session.ledger.events) == before, "failed work reload changed the player trace")
        bound_state(rejected["state"], manifest, routes[2])
        summary["failed_reload"] = {"confirmed_route": routes[2], "image_preserved": True,
                                    "generation_preserved": True, "trace_unchanged": True}

        if joined:
            invalid = json.loads(bad_sample.read_text())
            invalid["assets"] = dict(manifest["assets"])
            invalid["source_commit"] = "0" * 40
            bad_sample.write_text(json.dumps(invalid))
            mismatch = session.request("reload", ok=False, sample=str(bad_sample))
            require("source commit" in mismatch["error"] and mismatch["state"]["player_generation"] == confirmed["state"]["player_generation"],
                    "reload did not reject a mismatched source commit")
            bad_sample.write_text(json.dumps(manifest))
            (bad_sample.parent / manifest["assets"][routes[0]]["path"]).unlink()
            summary["source_commit_rejection"] = mismatch["error"]
        key = session.start_at(1)
        if joined:
            for op in ("pause", "resume"):
                ack = session.request(op, ok=False)
                require("not supported" in ack["error"] and ack["state"]["player"]["playing"] and
                        ack["state"]["player_generation"] == key[0],
                        "unsupported request interrupted the active work sequence")
            summary["unsupported_during_play"] = ["pause", "resume"]
        capture_rejected = session.request("snapshot", ok=False, label="playing-must-not-capture")
        require(capture_rejected["state"]["player"]["playing"] is True and
                not list(directory.glob("playing-must-not-capture*")),
                "active snapshot must be rejected without writing images or stopping playback")
        rejected_active = session.request("reload", ok=False, sample=str(bad_sample))
        if joined:
            require("Missing PNG for work/WP01" in rejected_active["error"], "missing route was not identified")
        require(rejected_active["state"]["player_generation"] == key[0] and
                rejected_active["state"]["manifest_sha256"] == confirmed["state"]["manifest_sha256"] and
                rejected_active["state"]["player"]["playing"] is True,
                "invalid reload interrupted or replaced the active native clip")
        session.wait(lambda row: row.get("kind") == "trace" and row["player_generation"] == key[0] and any(
            event["event"] == "complete" and event["playback_id"] == key[1] for event in row["events"]), timeout=5)
        final = session.quiet(final_route, baselines[final_route]["image_digest"])
        summary["failed_reload_during_playback"] = closing_measurements(
            session.ledger, key, manifest, final["state"], baselines[final_route]["image_digest"])
        summary["failed_reload_during_playback"].update(generation_preserved=True, completed_original_playback=True,
                                                       active_snapshot_rejected_without_output=True)

        key = session.start_at(2)
        replaced = session.request("reload", sample=str(sample))
        runtime_binding(replaced["state"], manifest, summary)
        require(replaced["state"]["player_generation"] == key[0] + 1, "successful work reload did not advance the player generation")
        require(bound_state(replaced["state"], manifest, entry) == baselines[entry]["image_digest"], "reload did not restore the entry pose")
        reload_record = {"control": "reload", "requested_frame": 2, "route": entry, "status": "passed"}
        summary["controls"].append(reload_record)
        cancellations.append((key, reload_record))
        session.watch(session.last_start_host + sequence["total_ms"] / 1000 + .35 - time.monotonic())
        observed = session.request("state")
        bound_state(observed["state"], manifest, entry)
        for cancelled, record in cancellations:
            record.update(cancelled_measurements(session.ledger, cancelled, manifest, observed["at_ms"]))

        session.request("reduce", value=True)
        generation = replaced["state"]["player_generation"]
        reduced_reload = session.request("reload", sample=str(sample))
        runtime_binding(reduced_reload["state"], manifest, summary)
        require(reduced_reload["state"]["player_generation"] == generation + 1 and
                reduced_reload["state"].get("reduced_motion") is True,
                "reload did not preserve active reduced motion")
        require(bound_state(reduced_reload["state"], manifest, final_route) == baselines[final_route]["image_digest"],
                "reload under reduced motion did not restore the reduced pose")
        session.request("reduce", value=False)
        session.quiet(final_route, baselines[final_route]["image_digest"])
        summary["reload_under_reduced_motion"] = {"route": final_route, "generation_incremented": True,
                                                  "release_does_not_replay": True}
        if joined:
            session.start_at(1)
        summary["shutdown"] = session.quit()
        summary["cleanup_sessions"].append(summary["shutdown"])
    finally:
        session.close()
        summary["resources"]["peak_by_generation"] = list(session.ledger.resources.values())

    # EOF and NSWindow's own close callback each get a separate native process.
    for ending in ("eof", "window-close"):
        ending_directory = output / ending
        ending_session = open_session(ending_directory, fixture)
        try:
            ending_ready = ending_session.wait(lambda row: row.get("kind") == "ready")
            runtime_binding(ending_ready["state"], manifest, summary)
            bound_state(ending_ready["state"], manifest, entry)
            ending_session.start_at(1)
            receipt = ending_session.quit(eof=True) if ending == "eof" else ending_session.close_window()
            summary["cleanup_sessions"].append(receipt)
        finally:
            ending_session.close()

    if joined:
        for receipt, folder in zip(summary["cleanup_sessions"], (directory, output / "eof", output / "window-close")):
            last = json.loads((folder / "session.ndjson").read_text().splitlines()[-1])
            require(last.get("kind") == "shutdown" and last.get("observers_removed") is True and
                    last.get("asset_routes") == last.get("cached_images") == 0,
                    "shutdown retained native observers or image sources")
            receipt.update(observers_removed=True, remaining_routes=0, remaining_cached_images=0)

    if fixture is not None:
        reduced_directory = output / "system-reduced-fixture"
        reduced = open_session(reduced_directory, "on")
        try:
            ready = reduced.wait(lambda row: row.get("kind") == "ready")
            runtime_binding(ready["state"], manifest, summary)
            require(ready["state"].get("system_motion_input") == "fixture" and
                    ready["state"].get("system_reduced_motion") is True and
                    ready["state"].get("user_reduced_motion") is False, "system reduction fixture identity differs")
            bound_state(ready["state"], manifest, final_route)
            static = reduced.request("select", pose="WP04")
            bound_state(static["state"], manifest, routes[1])
            reduced.request("reduce", value=False)
            fallback = reduced.request("play")
            bound_state(fallback["state"], manifest, final_route)
            reduced.quiet(final_route)
            summary["system_reduced_fixture"] = {"input": "synthetic_override", "initial_route": final_route,
                "actual_system_reduce_motion": ready["state"].get("actual_system_reduce_motion"),
                "effective_system_reduce_motion": True, "manual_static_route": routes[1],
                "blocked_play_fallback": final_route, "shutdown": reduced.quit(eof=True)}
        finally:
            reduced.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--synthetic", action="store_true")
    inputs.add_argument("--sample", type=Path, help="original sample.json prepared outside the checkout")
    parser.add_argument("--output", required=True, type=Path, help="new absolute directory outside the checkout")
    parser.add_argument("--binary", type=Path, help="existing instrumentation executable; otherwise build on macOS")
    parser.add_argument("--joined", action="store_true", help="Run the independent 14-pose close-to-empty-hands profile")
    args = parser.parse_args(argv)
    recipe = joined_sample if args.joined else closing_sample
    clip = joined_sample.CLIP if args.joined else CLIP
    output = prepare_output(args.output)
    started = time.monotonic()
    summary = {"schema": ("qiguang-work-close-putdown-native-acceptance/v1" if args.joined else "qiguang-work-closing-native-acceptance/v1"), "status": "running", "checkout": checkout(),
        "platform": platform.platform(), "python": platform.python_version(),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "input_kind": "synthetic" if args.synthetic else "original",
        "scope": "Actual WorkshopPlayer assignments and PortraitView offscreen rendering of the selected work profile",
        "full_residency": False, "human_original_review": "not_performed_by_driver",
        "physical_2x_display": "not_tested", "iphone": "not_tested", "pause_resume_supported": False}
    exit_code = 1
    try:
        require(sys.platform == "darwin", "AppKit execution requires macOS; native checks were not run")
        require(not summary["checkout"]["dirty"], "native acceptance requires a clean committed checkout")
        sample = recipe.prepare_sample(output / "sample", synthetic=True) if args.synthetic else args.sample.expanduser().resolve()
        manifest_sha = hashlib.sha256(sample.read_bytes()).hexdigest()
        manifest = recipe.verify_sample(sample)
        require(hashlib.sha256(sample.read_bytes()).hexdigest() == manifest_sha,
                "work sample manifest changed during verification")
        require(manifest["input_kind"] == summary["input_kind"], "original samples use --sample; fixtures use --synthetic")
        require(manifest["source_commit"] == summary["checkout"]["head"],
                "prepare the work sample on the current tested checkout")
        summary.update(manifest_sha256=manifest_sha,
                       sample_source_commit=manifest["source_commit"], asset_routes=len(manifest["assets"]), unique_png=len(manifest["assets"]))
        build_directory = output / "build"
        binary = args.binary.expanduser().resolve() if args.binary else build_directory / (
            "qiguang-work-close-putdown-sample" if args.joined else "qiguang-work-sample")
        if not args.binary:
            with (output / "build.log").open("w") as log:
                subprocess.run(["sh", str(AVATAR / "pet/build_qiguang_work_sample.sh"), str(build_directory), clip],
                               stdout=log, stderr=subprocess.STDOUT, check=True)
        summary["binary"] = {"sha256": hashlib.sha256(binary.read_bytes()).hexdigest(), "prebuilt": args.binary is not None}
        exercise(binary, sample, manifest, output, summary)
        summary["status"] = "passed"
        exit_code = 0
    except Exception as exc:
        summary["status"] = "not_run" if sys.platform != "darwin" else "failed"
        summary["error"] = {"type": type(exc).__name__, "message": str(exc)}
        print(f"Work closing native acceptance: {summary['status']}: {exc}", file=sys.stderr)
    finally:
        summary["finished_at"] = datetime.now(timezone.utc).isoformat()
        summary["elapsed_s"] = round(time.monotonic() - started, 3)
        summary["final_checkout"] = checkout()
        summary["clean_commit"] = summary["checkout"] == summary["final_checkout"] and not summary["checkout"]["dirty"]
        if summary["status"] == "passed" and not summary["clean_commit"]:
            summary["status"], exit_code = "failed", 1
            summary["error"] = {"type": "ValueError", "message": "checkout changed during native acceptance"}
        (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(f"Work closing native evidence: {output / 'summary.json'}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
