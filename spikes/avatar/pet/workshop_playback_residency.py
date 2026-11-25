"""Measure manual DeepSeek playback in the real AppKit workshop over wall-clock time.

Run with either an audited --pack or explicit --synthetic input. The latter checks
native playback and lifecycle behavior with generated pixels, not original art.
The default measured interval is 1800 seconds, after all image caches are warmed.
A full scenario sequence is always exercised; the last scenario may overrun the
requested interval. Native assignment timestamps, never the 1 s control cadence,
establish playback timing. JSONL output is streamed and in-memory state is bounded.
"""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import platform
import plistlib
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pet.workshop_trace import EXPRESSIONS, verify_eating, verify_interruption
from pet.evidence import FULL_RESIDENCY_SECONDS


RESOURCE_INTERVAL_SECONDS = 5
IDLE = {"selection": "待机", "frame": 0, "playing": False}
SYSTEM_MOTION_FIXTURE_ENV = "AETHERIA_TEST_SYSTEM_REDUCE_MOTION"
NATIVE_CAPTURE_ENV = "AETHERIA_WORKSHOP_CAPTURE"


def positive_seconds(value):
    try:
        result = int(value)
    except (ValueError, TypeError) as exc:
        raise argparse.ArgumentTypeError("seconds must be a positive integer") from exc
    if result <= 0:
        raise argparse.ArgumentTypeError("seconds must be a positive integer")
    return result


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    source = result.add_mutually_exclusive_group(required=True)
    source.add_argument("--pack", type=Path, help="complete, locally audited character pack")
    source.add_argument("--synthetic", action="store_true", help="generated pixels; not original-art acceptance")
    result.add_argument("--fixture-system-reduce-motion", choices=("on", "off"),
                        help="synthetic only: explicit system-motion input for this instrumented renderer; does not change system preferences")
    result.add_argument("--seconds", type=positive_seconds, default=FULL_RESIDENCY_SECONDS,
                        help=f"minimum measured wall-clock seconds after warmup (default: {FULL_RESIDENCY_SECONDS})")
    result.add_argument("--output", required=True, type=Path,
                        help="new private output directory outside the repository")
    return result


def parse_process_sample(raw, pid):
    """Parse only the owned renderer's ps row; do not scan other processes."""
    rows = [line.split() for line in raw.splitlines() if line.strip()]
    if len(rows) != 1 or len(rows[0]) != 3:
        raise ValueError("expected exactly one renderer PID / CPU / RSS row")
    try:
        found, cpu, rss_kib = int(rows[0][0]), float(rows[0][1]), int(rows[0][2])
    except ValueError as exc:
        raise ValueError("invalid renderer process sample") from exc
    if found != pid or not math.isfinite(cpu) or cpu < 0 or rss_kib < 0:
        raise ValueError("invalid renderer PID or resource values")
    return {"pid": found, "cpu_percent": cpu, "rss_mib": rss_kib / 1024}


def sample_process(pid):
    raw = subprocess.check_output(
        ["ps", "-p", str(pid), "-o", "pid=,pcpu=,rss="], text=True,
        timeout=5, env={**os.environ, "LC_ALL": "C"},
    )
    return parse_process_sample(raw, pid)


class ResourceTrend:
    """Online descriptive statistics; no thresholds or leak verdicts."""

    def __init__(self):
        self.count = 0
        self.first = self.last = None
        self.mean_time = self.mean_rss = self.sxx = self.sxy = 0.0
        self.cpu_sum = 0.0
        self.rss_min = self.cpu_min = math.inf
        self.rss_max = self.cpu_max = 0.0

    def add(self, sample):
        elapsed, rss, cpu = (sample[key] for key in ("elapsed_seconds", "rss_mib", "cpu_percent"))
        if any(not isinstance(value, (float, int)) or isinstance(value, bool)
               or not math.isfinite(value) or value < 0 for value in (elapsed, rss, cpu)):
            raise ValueError("resource samples require finite nonnegative values")
        if self.last is not None and elapsed <= self.last["elapsed_seconds"]:
            raise ValueError("resource sample time must increase")
        self.count += 1
        dt, dr = elapsed - self.mean_time, rss - self.mean_rss
        self.mean_time += dt / self.count
        self.mean_rss += dr / self.count
        self.sxx += dt * (elapsed - self.mean_time)
        self.sxy += dt * (rss - self.mean_rss)
        self.cpu_sum += cpu
        self.rss_min, self.rss_max = min(self.rss_min, rss), max(self.rss_max, rss)
        self.cpu_min, self.cpu_max = min(self.cpu_min, cpu), max(self.cpu_max, cpu)
        self.last = dict(sample)
        if self.first is None:
            self.first = dict(sample)

    def summary(self):
        if not self.count:
            return {"sample_count": 0}
        return {
            "sample_count": self.count, "first": self.first, "last": self.last,
            "rss_mib": {"min": self.rss_min, "max": self.rss_max, "mean": self.mean_rss,
                        "last_minus_first": self.last["rss_mib"] - self.first["rss_mib"],
                        "linear_slope_mib_per_hour": 3600 * self.sxy / self.sxx if self.sxx else None},
            "cpu_percent": {"min": self.cpu_min, "max": self.cpu_max,
                            "mean": self.cpu_sum / self.count},
            "source": "ps scoped to the owned renderer PID; RSS in MiB; macOS ps %CPU is a lifetime average",
            "interpretation": "descriptive observations only; no performance threshold or memory-leak verdict",
        }


class Journal:
    def __init__(self, stream, origin):
        self.stream, self.origin = stream, origin
        self.lock = threading.Lock()
        self.sequence = 0

    def write(self, kind, **fields):
        with self.lock:
            self.sequence += 1
            row = {"sequence": self.sequence, "elapsed_seconds": time.monotonic() - self.origin,
                   "kind": kind, **fields}
            self.stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            self.stream.flush()
            return row


class ResourceSampler:
    def __init__(self, pid, journal):
        self.pid, self.journal = pid, journal
        self.trend = ResourceTrend()
        self.error = None
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._sample, name="workshop-renderer-resources", daemon=True)

    def _sample(self):
        try:
            while not self.stop_event.is_set():
                sample = sample_process(self.pid)
                sample["elapsed_seconds"] = time.monotonic() - self.journal.origin
                self.trend.add(sample)
                self.journal.write("renderer_resource", sample=self.trend.count, **sample)
                if self.stop_event.wait(RESOURCE_INTERVAL_SECONDS):
                    return
        except Exception as exc:
            self.error = exc

    def check(self):
        if self.error:
            raise RuntimeError("renderer resource sampling failed") from self.error

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=6)
        if self.thread.is_alive():
            raise RuntimeError("renderer resource sampler failed to stop")
        self.check()


class TraceLedger:
    """Check continuity between native trace drains, including quiet snapshots."""

    def __init__(self):
        self.sequence = 0
        self.at_ms = 0
        self.captured_at_ms = 0
        self.cache = None
        self.snapshots = self.events = 0

    def accept(self, snapshot, *, warmup=False):
        events = snapshot.get("events")
        capacity, dropped = snapshot.get("capacity"), snapshot.get("dropped")
        if (type(capacity) is not int or capacity < 1 or type(dropped) is not int
                or dropped != 0 or not isinstance(events, list) or len(events) > capacity):
            raise ValueError("native trace is incomplete or exceeded its capacity")
        captured = snapshot.get("captured_at_ms")
        if (not isinstance(captured, (float, int)) or isinstance(captured, bool)
                or not math.isfinite(captured) or captured < self.captured_at_ms):
            raise ValueError("native snapshot clock moved backwards or is invalid")
        for row in events:
            if not isinstance(row, dict):
                raise ValueError("native trace event must be an object")
            if "capture" in row:
                raise ValueError("timed playback must run with native PNG capture disabled")
            seq, at = row.get("seq"), row.get("at_ms")
            if type(seq) is not int or seq != self.sequence + 1:
                raise ValueError("native trace sequence was lost, repeated or reordered")
            if (not isinstance(at, (float, int)) or isinstance(at, bool) or not math.isfinite(at)
                    or at < max(self.at_ms, self.captured_at_ms) or at > captured):
                raise ValueError("native event clock moved backwards or exceeds the snapshot")
            if (type(row.get("playback_id")) is not int or row["playback_id"] < 1
                    or type(row.get("frame")) is not int or row["frame"] < 0
                    or row.get("event") not in ("frame", "complete", "cancel", "static")
                    or any(not isinstance(row.get(key), str) or not row[key]
                           for key in ("selection", "image_key"))):
                raise ValueError("invalid native playback event")
            self.sequence, self.at_ms = seq, at
        cache = tuple(snapshot.get(name) for name in ("cached_images", "expression_images"))
        if any(type(value) is not int or value < 0 for value in cache):
            raise ValueError("invalid image-cache counts")
        if warmup:
            if cache[0] == 0 or cache[1] != len(EXPRESSIONS):
                raise ValueError("image caches were not fully warmed")
            self.cache = cache
        elif self.cache is None or cache != self.cache:
            raise ValueError(f"warmed image-cache counts changed: {self.cache} -> {cache}")
        self.captured_at_ms = captured
        self.snapshots += 1
        self.events += len(events)

    def summary(self):
        return {"validated_snapshots": self.snapshots, "validated_events": self.events,
                "last_native_sequence": self.sequence, "dropped_in_validated_snapshots": 0,
                "warmed_cached_images": self.cache[0] if self.cache else None,
                "warmed_expression_images": self.cache[1] if self.cache else None}


def settled(snapshot, selection="待机"):
    state = snapshot.get("state")
    if (state != {"selection": selection, "frame": 0, "playing": False}
            or type(state.get("frame")) is not int or state.get("playing") is not False
            or snapshot.get("active_timers") not in (False, 0)):
        raise ValueError(f"expected settled {selection} and no active timer")


def verify_clip(snapshot, clip):
    """Require the clip's exact routes once in order and its original completion."""
    events = snapshot["events"]
    keys = [("mirror/" if clip.get("mirror") else "") + route for route in clip["frames"]]
    if (len(events) != len(keys) + 1
            or [row["event"] for row in events] != ["frame"] * len(keys) + ["complete"]):
        raise ValueError("clip must assign each frame once and complete once")
    first = events[0]
    if (any(row["playback_id"] != first["playback_id"] for row in events)
            or [row["frame"] for row in events[:-1]] != list(range(len(keys)))
            or [row["image_key"] for row in events[:-1]] != keys
            or any(row["selection"] != clip["name"] for row in events[:-1])):
        raise ValueError("clip order, routes or playback identity do not match")
    complete = events[-1]
    if (complete["selection"], complete["frame"], complete["image_key"]) != ("待机", 0, "portrait"):
        raise ValueError("clip did not complete on the idle portrait")
    settled(snapshot)
    return {"playback_id": first["playback_id"], "frames": len(keys),
            "native_duration_ms": complete["at_ms"] - first["at_ms"],
            "configured_duration_ms": sum(clip["ms"]), "image_keys_verified": True}


def verify_static(snapshot, selection, image_key):
    events = snapshot["events"]
    kind = "frame" if selection == "等待确认" else "static"
    if (len(events) != 1 or (events[0]["event"], events[0]["selection"],
                            events[0]["frame"], events[0]["image_key"])
            != (kind, selection, 0, image_key)):
        raise ValueError("static selection was overwritten or replayed")
    settled(snapshot, selection)
    return {"selection": selection, "image_key": image_key,
            "native_held_ms": snapshot["captured_at_ms"] - events[0]["at_ms"]}


def window_status(row):
    fields = ("event", "native_portrait", "visible", "occluded", "workshop",
              "motion_allowed", "system_reduce_motion", "effective_system_reduce_motion",
              "system_motion_input", "user_reduce_motion", "paused")
    return {key: row[key] for key in fields if key in row}


def verify_preflight(window, menu, options, *, fixture_system_reduce_motion=None):
    """Reject unavailable motions explicitly instead of waiting for a selection event."""
    if fixture_system_reduce_motion is not None and (
        window.get("system_motion_input") != "fixture"
        or window.get("effective_system_reduce_motion") is not (fixture_system_reduce_motion == "on")
    ):
        raise RuntimeError("the requested renderer system-motion fixture was not applied")
    groups = {"角色动作": ["待机", *(clip["name"] for clip in options["clips"])],
              "角色表情": ["待机", *EXPRESSIONS]}
    unavailable = {group: [name for name in names if menu.get(group, {}).get(name) is not True]
                   for group, names in groups.items()}
    unavailable = {group: names for group, names in unavailable.items() if names}
    if unavailable or window.get("motion_allowed") is False:
        detail = {"unavailable": unavailable, "window": window_status(window)}
        raise RuntimeError("workshop motion preflight failed: " + json.dumps(detail, ensure_ascii=False))


@contextmanager
def failure_diagnostics(probe, summary):
    """On failure, observe the owned window without retrying the failed scenario."""
    try:
        yield
    except BaseException:
        diagnostics = summary["failure_diagnostics"] = {}
        for action, kind in (("inspect", "window"), ("inspect_workshop_trace", "workshop_trace")):
            if probe.process.poll() is not None:
                diagnostics["renderer_exit_code"] = probe.process.returncode
                break
            after = probe.runtime.sequence
            probe.runtime.actions.append(action)
            try:
                row = probe.wait(lambda row, expected=kind: row.get("kind") == expected and (
                    expected != "window" or row.get("event") == "inspect"), after, timeout=3)
                diagnostics[kind] = window_status(row) if kind == "window" else row["snapshot"]
            except Exception as exc:
                diagnostics["unanswered_probe"] = action
                diagnostics["error"] = {"type": type(exc).__name__, "message": str(exc)}
                break
        raise


def _warm(probe, options, ledger):
    for expression in EXPRESSIONS:
        probe.select(expression, False)
    for clip in options["clips"]:
        probe.select(clip["name"], bool(clip["ms"][0]))
    probe.select("待机", False)
    snapshot = probe.trace()
    ledger.accept(snapshot, warmup=True)
    settled(snapshot)
    expected = {"workshop/expressions"}
    for clip in options["clips"]:
        expected.update(clip["frames"])
        if clip.get("mirror"):
            expected.update("mirror/" + key for key in clip["frames"])
    if snapshot["cached_images"] != len(expected):
        raise ValueError("not every expected image and mirrored image was cached during warmup")
    return snapshot


def _scenario(probe, name, clips, expression):
    """Control only at Probe cadence; analyze timing using the returned native trace."""
    if name in clips and name != "等待确认":
        clip = clips[name]
        probe.select(name, True)
        time.sleep(sum(clip["ms"]) / 1000 + .2)
        snapshot = probe.trace()
        detail = verify_eating(snapshot, clip["frames"]) if name == "休闲" else verify_clip(snapshot, clip)
    elif name == "static_wait":
        probe.select("等待确认", False)
        snapshot = probe.trace()
        detail = verify_static(snapshot, "等待确认", clips["等待确认"]["frames"][0])
    elif name == "static_expression":
        probe.select(expression, False)
        snapshot = probe.trace()
        detail = verify_static(snapshot, expression, f"expression/{EXPRESSIONS.index(expression)}")
    else:
        probe.select("休闲", True)
        observe_until = time.monotonic() + 4.8
        replacement = "待机"
        if name == "interrupt_expression":
            replacement = expression
            probe.select(expression, False)
        else:
            action = {"hide_restore": "hide", "reduced_motion": "reduce", "pause_resume": "still"}[name]
            stopped = probe.window(action, action)
            if stopped["workshop"] != IDLE:
                raise ValueError(f"{action} did not cancel the active motion")
            if action == "hide" and stopped["visible"]:
                raise ValueError("hide left the panel visible")
            denied = probe.denied("休闲")
            if denied["workshop"] != IDLE:
                raise ValueError("disabled motion was accepted")
            resumed = probe.window("restore", "restored") if action == "hide" else probe.window(action, action)
            if resumed["workshop"] != IDLE or not resumed["visible"]:
                raise ValueError("restoring motion replayed an old clip or left the panel hidden")
        remaining = observe_until - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        snapshot = probe.trace()
        detail = verify_interruption(snapshot, replacement)
    return snapshot, detail


def validate_fixture_input(synthetic, value):
    if value not in (None, "on", "off"):
        raise ValueError("fixture system reduce motion must be on or off")
    if value is not None and not synthetic:
        raise ValueError("--fixture-system-reduce-motion requires --synthetic and cannot be used with --pack")


@contextmanager
def renderer_fixture_environment(value):
    """Scope the explicit fixture to this renderer; never inherit an outside input."""
    with patch.dict(os.environ):
        os.environ.pop(SYSTEM_MOTION_FIXTURE_ENV, None)
        # A2's opt-in per-assignment PNG export belongs to visual review, outside timed runs.
        os.environ.pop(NATIVE_CAPTURE_ENV, None)
        if value is not None:
            os.environ[SYSTEM_MOTION_FIXTURE_ENV] = {"on": "1", "off": "0"}[value]
        yield


def exercise(options, media, seconds, output, summary, *, fixture_system_reduce_motion=None):
    # AppKit and Core are deliberately lazy: --help and analysis tests run on Linux.
    if sys.platform != "darwin":
        raise RuntimeError("native workshop residency requires macOS / AppKit")
    from assets import Catalog
    from pet_window import build, owned_host, parser as window_parser
    from pet.workshop_acceptance import domain_state, session

    with TemporaryDirectory(prefix="aeth-workshop-playback-") as temp:
        root = Path(temp)
        args = window_parser().parse_args([
            "--state", str(root), "--start-host", "mock", "--core-state", str(root / "core"),
        ])
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True}))
        args.probe, args.appearance = True, "DeepSeek"
        binary, catalog = build(args, root / "build"), Catalog(root / "assets")
        with owned_host(args):
            before = domain_state(args.core_state)
            if not before:
                raise ValueError("isolated mock Host has no protected-domain tables")
            process = None
            probe = None
            try:
                with patch("run.read_portrait", return_value=media["portrait"]), patch(
                    "run.read_workshop", return_value=(options, {k: v for k, v in media.items() if k != "portrait"})
                ), renderer_fixture_environment(fixture_system_reduce_motion), session(
                    args, binary, catalog, output / "native.jsonl"
                ) as probe, failure_diagnostics(probe, summary):
                    process = probe.process
                    initial = probe.window()
                    if not initial["native_portrait"] or not initial["visible"]:
                        raise ValueError("the DeepSeek native portrait is not visible")
                    if (initial["width"], initial["height"]) != (186, 248):
                        raise ValueError("the native panel did not retain the expected logical size")
                    menu = probe.menu()
                    summary["preflight"] = {"window": window_status(initial), "menu": menu}
                    verify_preflight(initial, menu, options,
                                     fixture_system_reduce_motion=fixture_system_reduce_motion)
                    ledger = TraceLedger()
                    summary["warmup"] = _warm(probe, options, ledger)
                    origin = time.monotonic()
                    summary["measurement_started_at"] = datetime.now(timezone.utc).isoformat()
                    scenarios = [clip["name"] for clip in options["clips"] if clip["ms"][0]] + [
                        "static_wait", "static_expression", "interrupt_expression",
                        "hide_restore", "reduced_motion", "pause_resume",
                    ]
                    clips = {clip["name"]: clip for clip in options["clips"]}
                    completed = {name: 0 for name in scenarios}
                    summary["scenarios"] = completed
                    with (output / "residency.jsonl").open("w", encoding="utf-8") as stream:
                        journal = Journal(stream, origin)
                        sampler = ResourceSampler(probe.process.pid, journal)
                        sampler.start()
                        index = 0
                        try:
                            while time.monotonic() - origin < seconds or index < len(scenarios):
                                sampler.check()
                                name = scenarios[index % len(scenarios)]
                                expression = EXPRESSIONS[(index // len(scenarios)) % len(EXPRESSIONS)]
                                journal.write("scenario_started", scenario=name, iteration=completed[name] + 1)
                                snapshot, detail = _scenario(probe, name, clips, expression)
                                ledger.accept(snapshot)
                                completed[name] += 1
                                journal.write("scenario_passed", scenario=name, detail=detail,
                                              native_sequence=ledger.sequence, state=snapshot["state"],
                                              cached_images=snapshot["cached_images"],
                                              expression_images=snapshot["expression_images"])
                                index += 1
                            probe.select("待机", False)
                            final = probe.trace()
                            ledger.accept(final)
                            verify_static(final, "待机", "portrait")
                            summary["final_state"] = final["state"]
                            summary["final_active_timers"] = final["active_timers"]
                            summary["coverage_complete"] = all(completed.values())
                            journal.write("final_state", snapshot=final)
                        finally:
                            summary["trace"] = ledger.summary()
                            try:
                                sampler.stop()
                            finally:
                                summary["actual_elapsed_seconds"] = round(time.monotonic() - origin, 6)
                                summary["resources"] = sampler.trend.summary()
                                if sampler.error:
                                    summary["resources"]["sampling_error"] = str(sampler.error)
                                summary["journal_records"] = journal.sequence
                        probe.quit()
                        summary["renderer_exit_code"] = probe.process.returncode
            finally:
                if process is not None:
                    summary["renderer_exit_code"] = process.poll()
                if probe is not None:
                    for row in reversed(probe.runtime.recent()):
                        if row.get("kind") == "workshop_trace":
                            summary["last_observed_state"] = row["snapshot"]["state"]
                            summary["last_observed_active_timers"] = row["snapshot"]["active_timers"]
                            break
                unchanged = before == domain_state(args.core_state)
                summary["protected_domain_tables"] = len(before)
                summary["protected_domain_rows_unchanged"] = unchanged
            if not unchanged:
                raise ValueError("protected-domain rows changed during workshop residency")


@contextmanager
def saved_summary(output, summary):
    """Always retain a concrete report, including setup and native assertion failures."""
    started = time.monotonic()
    try:
        yield summary
        summary["status"] = "passed"
    except BaseException as exc:
        summary["status"] = "failed"
        summary["error"] = {"type": type(exc).__name__, "message": str(exc)}
        raise
    finally:
        summary["total_wall_seconds"] = round(time.monotonic() - started, 6)
        temporary = output / "summary.json.tmp"
        temporary.write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        temporary.replace(output / "summary.json")


def source_provenance():
    repository = Path(__file__).resolve().parents[3]
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repository), *args], text=True, timeout=5).strip()

    provenance = {"source_commit": git("rev-parse", "--verify", "HEAD^{commit}"),
                  "source_tree_dirty": bool(git("status", "--porcelain", "--untracked-files=normal"))}
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    if event_path:
        event = json.loads(Path(event_path).read_text(encoding="utf-8"))
        head = event.get("pull_request", {}).get("head", {}).get("sha")
        if head:
            provenance["pull_request_head"] = head
    return provenance


def verify_completion(summary):
    """A passing report requires duration, native cleanup, samples and no Core writes."""
    elapsed = summary.get("actual_elapsed_seconds")
    if (not isinstance(elapsed, (float, int)) or isinstance(elapsed, bool)
            or not math.isfinite(elapsed) or elapsed < summary["requested_seconds"]):
        raise ValueError("measured residency did not cover the requested wall-clock duration")
    if summary.get("coverage_complete") is not True:
        raise ValueError("required residency scenarios were not all completed")
    if type(summary.get("renderer_exit_code")) is not int or summary["renderer_exit_code"] != 0:
        raise ValueError("owned native renderer did not exit successfully")
    if (summary.get("protected_domain_rows_unchanged") is not True
            or type(summary.get("protected_domain_tables")) is not int
            or summary["protected_domain_tables"] < 1):
        raise ValueError("protected Core domains were changed or not verified")
    if summary.get("final_state") != IDLE or summary.get("final_active_timers") not in (False, 0):
        raise ValueError("native renderer did not finish idle with no active timer")
    if summary.get("resources", {}).get("sample_count", 0) < 1:
        raise ValueError("renderer OS resource measurements are missing")


def run(pack, synthetic, seconds, output, *, fixture_system_reduce_motion=None):
    validate_fixture_input(synthetic, fixture_system_reduce_motion)
    from pet.workshop_inputs import asset_provenance, load_inputs, prepare_output

    output = prepare_output(output)
    summary = {
        "schema": "workshop-playback-residency/v1", "run_kind": "manual_playback",
        "bound_session": False, "native_png_capture": False,
        "appearance": "DeepSeek", "status": "running",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(), "machine": platform.machine(),
        "source": "synthetic" if synthetic else "audited_pack", "synthetic": synthetic,
        "fixture_system_reduce_motion": fixture_system_reduce_motion,
        "scope": ("generated pixels; native playback/lifecycle acceptance only; not original-art acceptance"
                  if synthetic else "audited local pack; native image-assignment and lifecycle acceptance"),
        "requested_seconds": seconds, "actual_elapsed_seconds": 0,
        "full_residency_criterion_seconds": FULL_RESIDENCY_SECONDS,
        "timing_source": "native image-assignment timestamps; 1 s Probe commands are control only",
        "resource_interval_seconds": RESOURCE_INTERVAL_SECONDS,
        "duration_policy": "after cache warmup; at least one complete scenario sequence; finish the active scenario",
        "original_art_visual_approval": False,
    }
    with saved_summary(output, summary):
        summary.update(source_provenance())
        options, media = load_inputs(pack=pack, synthetic=synthetic)
        summary["asset_provenance"] = asset_provenance(media)
        exercise(options, media, seconds, output, summary,
                 fixture_system_reduce_motion=fixture_system_reduce_motion)
        verify_completion(summary)
    return summary


def main():
    cli = parser()
    args = cli.parse_args()
    try:
        validate_fixture_input(args.synthetic, args.fixture_system_reduce_motion)
    except ValueError as exc:
        cli.error(str(exc))
    def terminated(signum, _frame):
        # SIGINT already raises KeyboardInterrupt; preserve the report on SIGTERM too.
        raise SystemExit(128 + signum)

    previous_term = signal.signal(signal.SIGTERM, terminated)
    try:
        summary = run(args.pack, args.synthetic, args.seconds, args.output,
                      fixture_system_reduce_motion=args.fixture_system_reduce_motion)
    except Exception as exc:
        print(f"workshop playback residency failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous_term)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
