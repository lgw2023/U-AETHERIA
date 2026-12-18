"""Condense private Spike traces into reproducible numeric evidence without commands, URLs or text."""

import argparse
from collections import Counter
from itertools import groupby
import json
import math
from pathlib import Path
import statistics


FULL_RESIDENCY_SECONDS = 3 * 60


def full_residency(elapsed_s):
    return elapsed_s >= FULL_RESIDENCY_SECONDS


def read(path):
    return [json.loads(l) for l in path.read_text().splitlines()]


def dist(values):
    if not values:
        return {"n": 0}
    a = sorted(values)
    return {
        "n": len(a),
        "p05": round(a[math.ceil(0.05 * len(a)) - 1], 2),
        "p50": round(statistics.median(a), 2),
        "p95": round(a[math.ceil(0.95 * len(a)) - 1], 2),
        "max": round(a[-1], 2),
    }


def startup(rows):
    complete = next(r for r in rows if r["kind"] == "scenarios_complete")
    results = complete["results"]
    stages = {}
    samples = {}
    trials = []
    for item in results:
        if "iteration" not in item:
            continue
        boundary = next(r for r in rows if r["seq"] == item["end"])
        start = next(
            r
            for r in reversed(rows[: item["end"]])
            if r["kind"] == "attempt"
            and r["scenario"] == item["scenario"]
            and r["iteration"] == item["iteration"]
        )
        events = [r for r in rows if start["seq"] < r["seq"] <= boundary["seq"]]
        # The interactive benchmark controls the actual menu. Its polling interval is separate from rendering.
        dispatch = next((r for r in events if r["kind"] == "control_dispatch"), start)
        duration = round(boundary["elapsed_ms"] - dispatch["elapsed_ms"], 2)
        samples.setdefault(item["scenario"], []).append(duration)
        row = {
            "scenario": item["scenario"],
            "iteration": item["iteration"],
            "to_core_receipt_ms": duration,
        }
        if item["scenario"] in ("cold", "cache_start", "crash_recovery"):
            timing = {
                r["stage"]: round(r["elapsed_ms"] - start["elapsed_ms"], 2)
                for r in events
                if r["kind"] == "stage"
            }
            row["stages_ms"] = timing
            for k, v in timing.items():
                stages.setdefault((item["scenario"], k), []).append(v)
        trials.append(row)
    failures = [
        {
            k: v
            for k, v in r.items()
            if k
            in (
                "scenario",
                "outcome",
                "old_core",
                "new_core",
                "renderer_pid",
                "host_pid",
                "new_dsh",
            )
        }
        for r in results
        if "iteration" not in r
    ]
    for r in failures:
        if r["scenario"] not in ("deadline", "wk_detached"):
            continue
        action = "stall" if r["scenario"] == "deadline" else "detach_web"
        begin = next(
            x for x in rows if x["kind"] == "control_dispatch" and x["action"] == action
        )
        end = next(x for x in results if x["scenario"] == r["scenario"])["end"]
        r["elapsed_ms"] = round(rows[end - 1]["elapsed_ms"] - begin["elapsed_ms"], 2)
    return {
        "host_ready": next(
            {k: r[k] for k in ("host_pid", "core_pid", "dsh_pid", "elapsed_ms")}
            for r in rows
            if r.get("stage") == "host_ready"
        ),
        "distribution_ms": {k: dist(v) for k, v in samples.items()},
        "stage_distribution_ms": {
            scenario: {
                stage: dist(values)
                for (label, stage), values in stages.items()
                if label == scenario
            }
            for scenario in ("cold", "cache_start", "crash_recovery")
        },
        "trials": trials,
        "faults": failures,
    }


def displays(rows):
    assert any(r["kind"] == "display_suite_complete" for r in rows)
    out = []
    cross = []
    for r in rows:
        if r["kind"] != "window":
            continue
        out.append(
            {
                k: r[k]
                for k in (
                    "seq",
                    "elapsed_ms",
                    "event",
                    "scale",
                    "screens",
                    "screen_width",
                    "width",
                    "inside_work_area",
                    "on_space",
                    "occluded",
                    "click_through",
                    "floating",
                    "generation",
                )
                if k in r
            }
        )
    for i, r in enumerate(rows):
        if r.get("kind") == "control_dispatch" and r.get("action") == "move":
            done = next(
                (v for v in rows[i + 1 :] if v.get("stage") == "core_receipt"), None
            )
            if done:
                cross.append(round(done["elapsed_ms"] - r["elapsed_ms"], 2))
    return {
        "cycle_count": sum(r["kind"] == "mixed_complete" for r in rows),
        "transitions": out,
        "cross_screen_to_core_receipt_ms": dist(cross),
        "verified_drawing_buffers": sorted(
            {
                (r["width"], r["height"])
                for r in rows
                if r.get("stage") == "nontransparent_frame"
            }
        ),
    }


def window_cycles(rows, start, end):
    events = [r for r in rows if r["pid"] == start["pid"] and r["seq"] <= end["seq"]]
    controls = [
        r for r in events if r["kind"] == "control_dispatch" and r["seq"] > start["seq"]
    ]
    if [r["action"] for r in controls] != ["hide", "restore", "hide", "restore"]:
        raise ValueError("full residency requires both scheduled hide/restore cycles")

    def frame(r):
        return r["kind"] == "metal_frame" or r.get("stage") == "visible_frame"

    result = []
    # Only window transitions measure how long the panel was actually hidden. A user
    # may show it before a scheduled restore; a later idempotent restore is not a frame.
    hides = [r for r in events if r.get("event") == "hide" and r["seq"] > start["seq"]]
    for hide, limit in zip(hides, [*hides[1:], end]):
        restore = next(
            (
                r
                for r in events
                if hide["seq"] < r["seq"] < limit["seq"]
                and r.get("event") == "restored"
            ),
            None,
        )
        if restore is None:
            raise ValueError("hidden window did not restore within this cycle")
        scheduled = next(
            (
                (h, r)
                for h, r in zip(controls[::2], controls[1::2])
                if h["seq"] < hide["seq"] < r["seq"]
            ),
            None,
        )
        before = next(
            r for r in reversed(events) if r["seq"] < hide["seq"] and frame(r)
        )
        hidden = [r for r in events if hide["seq"] < r["seq"] < restore["seq"]]
        after = [r for r in events if restore["seq"] < r["seq"] <= limit["seq"]]
        rebuilt = next(
            (r for r in after if frame(r) and r["generation"] > before["generation"]),
            None,
        )
        if rebuilt is None:
            raise ValueError(
                "no new visible generation in the scheduled restore interval"
            )
        ticks = [
            r["ticks"]
            for r in hidden
            if r["kind"] == "sampling" and r.get("visible") is False and "ticks" in r
        ]
        cpu = [
            r["shell_cpu"] + sum(p["cpu"] for p in r["webkit"].values())
            for r in hidden
            if r["kind"] == "os_sample"
            and r["elapsed_ms"] - hide["elapsed_ms"] >= 30000
        ]
        result.append(
            {
                "hide_origin": "scheduled" if scheduled else "additional_window_action",
                "restored_before_scheduled_action": bool(
                    scheduled and restore["seq"] < scheduled[1]["seq"]
                ),
                "hide_s": round((hide["elapsed_ms"] - start["elapsed_ms"]) / 1000, 2),
                "hidden_s": round(
                    (restore["elapsed_ms"] - hide["elapsed_ms"]) / 1000, 2
                ),
                "generation_before": before["generation"],
                "generation_after": rebuilt["generation"],
                "released": any(
                    r["kind"] == "suspended"
                    and (
                        r.get("active_canvases") == 0
                        or r.get("resources_released") is True
                    )
                    for r in events
                    if before["seq"] < r["seq"] < restore["seq"]
                ),
                "settled_hidden_cpu": dist(cpu),
                "hidden_metal_tick_range": [min(ticks), max(ticks)] if ticks else None,
                "restore_to_visible_ms": round(
                    rebuilt["elapsed_ms"] - restore["elapsed_ms"], 2
                ),
                "core_receipt": any(
                    r.get("stage") == "core_receipt"
                    and r["generation"] == rebuilt["generation"]
                    and r["seq"] > rebuilt["seq"]
                    for r in after
                ),
            }
        )
    return result


def residency(rows, partial=False):
    start = next(r for r in rows if r["kind"] == "residency_start")
    end = next((r for r in rows if r["kind"] == "residency_end"), None)
    if partial:
        if end:
            raise ValueError("use residency for a completed run")
        end = next(r for r in reversed(rows) if r["kind"] == "os_sample")
        observed = round((end["elapsed_ms"] - start["elapsed_ms"]) / 1000, 2)
    else:
        if not end or not full_residency(end["elapsed_s"]) or end["elapsed_s"] < start["duration_s"]:
            raise ValueError(
                f"residency needs the requested duration and at least {FULL_RESIDENCY_SECONDS} continuous seconds"
            )
        observed = end["elapsed_s"]
    assert start["pid"] == end["pid"]
    process = next(r for r in rows if r["kind"] == "process_started")
    assert process["pid"] == start["pid"]
    visible_frames = [
        r
        for r in rows
        if r["pid"] == start["pid"]
        and (r.get("stage") == "visible_frame" or r["kind"] == "metal_frame")
    ]
    first_frame = visible_frames[0]
    recoveries = []
    if partial:
        for r in rows:
            if r["kind"] == "control_dispatch" and r["action"] == "restore":
                rebuilt = next(v for v in visible_frames if v["seq"] > r["seq"])
                recoveries.append(
                    {
                        "generation": rebuilt["generation"],
                        "visible_ms": round(rebuilt["elapsed_ms"] - r["elapsed_ms"], 2),
                    }
                )
    health = [
        {k: r[k] for k in ("host_pid", "core_pid", "dsh_pid", "runtime")}
        for r in rows
        if r["kind"] == "health" and r["pid"] == start["pid"]
    ]
    samples = []
    frames = []
    counts = Counter()
    receipts = set()
    duplicates = 0
    live = {}
    for r in rows:
        if r["pid"] != start["pid"] or r["elapsed_ms"] > end["elapsed_ms"]:
            continue
        kind = r["kind"]
        if kind == "receipt":
            k = (r["presentation_generation"], r["command_id"], r["status"])
            duplicates += k in receipts
            receipts.add(k)
            counts[r["status"]] += 1
        if kind == "sampling":
            live = {
                k: r[k]
                for k in (
                    "visible",
                    "resource_count",
                    "stopped",
                    "ticks_delta",
                    "ticks",
                    "native_hidden",
                    "generation",
                )
                if k in r
            }
            if live.get("visible"):
                frames.extend(1000 / ms for ms in r.get("frames", []) if ms > 0)
        if kind == "suspended":
            live = {
                "visible": False,
                "resource_count": r.get("active_canvases"),
                "generation": r.get("generation"),
            }
        if not partial and (kind == "metal_frame" or r.get("stage") == "visible_frame"):
            live = {"visible": True, "generation": r["generation"]}
        if kind == "os_sample":
            sample = {
                "t_s": round((r["elapsed_ms"] - start["elapsed_ms"]) / 1000, 2),
                "cpu": r["shell_cpu"],
                "rss_mib": round(r["shell_mib"], 2),
                "whole_gpu_pct": r["system_gpu"],
                "webkit": r["webkit"],
                **live,
            }
            samples.append(sample)
    assets = [r for r in rows if r["kind"] == "suspended" and r["seq"] < end["seq"]]
    span = min(600, observed / 3)
    warm = [s for s in samples if span <= s["t_s"] < 2 * span and s.get("visible")]
    last = [s for s in samples if s["t_s"] >= observed - span and s.get("visible")]

    def footprint(s):
        return s["rss_mib"] + sum(p["rss_mib"] for p in s["webkit"].values())

    report = {
        "completed": not partial,
        "requested_s": start["duration_s"],
        "observed_s": observed,
        "backend": process["backend"],
        "renderer_pid": end["pid"],
        "pid_continuous": True,
        "health_transitions": [value for value, _ in groupby(health)],
        "process_to_first_visible_ms": round(
            first_frame["elapsed_ms"] - process["elapsed_ms"], 2
        ),
        "menu_restore_to_visible": recoveries,
        "os_samples": len(samples),
        "frame_fps": dist(frames),
        "shell_cpu": dist([s["cpu"] for s in samples]),
        "system_gpu_pct": dist(
            [s["whole_gpu_pct"] for s in samples if s["whole_gpu_pct"] is not None]
        ),
        "rss_shell_mib": dist([s["rss_mib"] for s in samples]),
        "sum_cpu_visible": dist(
            [
                s["cpu"] + sum(v["cpu"] for v in s["webkit"].values())
                for s in samples
                if s.get("visible") is True
            ]
        ),
        "sum_cpu_hidden": dist(
            [
                s["cpu"] + sum(v["cpu"] for v in s["webkit"].values())
                for s in samples
                if s.get("visible") is False
            ]
        ),
        "sum_rss_mib_early_visible": dist([footprint(s) for s in warm]),
        "sum_rss_mib_last_observed_visible": dist([footprint(s) for s in last]),
        "suspensions": len(assets),
        "suspensions_released": sum(
            r.get("active_canvases") == 0 or r.get("resources_released") is True
            for r in assets
        ),
        "receipt_states": dict(counts),
        "distinct_commands": len({(g, i) for g, i, _ in receipts}),
        "duplicate_receipt_states": duplicates,
        "samples": samples,
    }
    if not partial:
        report["initial_panel"] = {
            k: start[k]
            for k in ("width_pt", "height_pt", "backing_scale")
            if k in start
        }
        report["screen_changes"] = [
            {
                "at_s": round((r["elapsed_ms"] - start["elapsed_ms"]) / 1000, 2),
                "screen_width_pt": r["screen_width"],
                "scale": r["scale"],
                "screens": r["screens"],
                "panel_width_pt": r["width"],
                "panel_height_pt": r.get("height"),
                "inside_work_area": r["inside_work_area"],
            }
            for r in rows
            if r["pid"] == start["pid"]
            and r.get("event") == "screens_changed"
            and r["seq"] <= end["seq"]
        ]
        report["observed_panel_sizes_pt"] = sorted(
            {
                (r["width"], r["height"])
                for r in rows
                if r["pid"] == start["pid"]
                and r["kind"] == "window"
                and "height" in r
                and start["seq"] <= r["seq"] <= end["seq"]
            }
        )
        if not any(
            r["kind"] == "process_ended"
            and r["pid"] == start["pid"]
            and r["seq"] > end["seq"]
            and r["returncode"] == 0
            for r in rows
        ):
            raise ValueError("full residency requires a clean renderer exit")
        report["start_wall_ms"] = start["wall_ms"]
        report["end_wall_ms"] = end["wall_ms"]
        report["renderer_exit_code"] = 0
        cycles = window_cycles(rows, start, end)
        report["window_cycles"] = cycles
        report["menu_restore_to_visible"] = [
            {
                "generation": c["generation_after"],
                "visible_ms": c["restore_to_visible_ms"],
            }
            for c in cycles
        ]
        report["visible_rss_mib_per_10min"] = [
            {
                "start_s": t,
                **dist(
                    [
                        footprint(s)
                        for s in samples
                        if t <= s["t_s"] < t + 600 and s.get("visible")
                    ]
                ),
            }
            for t in range(0, start["duration_s"], 600)
        ]
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "mode", choices=("startup", "displays", "residency", "residency-partial")
    )
    p.add_argument("trace", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    functions = {
        "startup": startup,
        "displays": displays,
        "residency": residency,
        "residency-partial": lambda rows: residency(rows, partial=True),
    }
    args.output.write_text(
        json.dumps(functions[args.mode](read(args.trace)), ensure_ascii=False, indent=2)
        + "\n"
    )
