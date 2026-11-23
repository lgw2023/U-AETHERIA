"""Condense private Spike traces into reproducible numeric evidence without commands, URLs or text."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import statistics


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


def residency(rows):
    start = next(r for r in rows if r["kind"] == "residency_start")
    end = next(r for r in rows if r["kind"] == "residency_end")
    assert (
        start["pid"] == end["pid"] and end["elapsed_s"] >= start["duration_s"] >= 7200
    )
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
                "resource_count": r.get("active_canvases", 0),
                "generation": r.get("generation"),
            }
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
    assets = [r for r in rows if r["kind"] == "suspended"]
    warm = [s for s in samples if 600 <= s["t_s"] <= 1200 and s.get("visible")]
    last = [
        s for s in samples if s["t_s"] >= end["elapsed_s"] - 600 and s.get("visible")
    ]

    def footprint(s):
        return s["rss_mib"] + sum(p["rss_mib"] for p in s["webkit"].values())

    return {
        "duration_s": end["elapsed_s"],
        "renderer_pid": end["pid"],
        "pid_continuous": True,
        "os_samples": len(samples),
        "frame_fps": dist(frames),
        "shell_cpu": dist([s["cpu"] for s in samples]),
        "system_gpu_pct": dist(
            [s["whole_gpu_pct"] for s in samples if s["whole_gpu_pct"] is not None]
        ),
        "rss_shell_mib": dist([s["rss_mib"] for s in samples]),
        "sum_rss_mib_early_visible": dist([footprint(s) for s in warm]),
        "sum_rss_mib_final_visible": dist([footprint(s) for s in last]),
        "suspensions": len(assets),
        "suspensions_released": sum(
            r.get("active_canvases") == 0 or r.get("resources_released") is True
            for r in assets
        ),
        "receipt_states": dict(counts),
        "duplicate_receipt_states": duplicates,
        "samples": samples,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("startup", "displays", "residency"))
    p.add_argument("trace", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    functions = {"startup": startup, "displays": displays, "residency": residency}
    args.output.write_text(
        json.dumps(functions[args.mode](read(args.trace)), ensure_ascii=False, indent=2)
        + "\n"
    )
