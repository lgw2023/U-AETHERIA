"""Validate the private residency logs and emit a shareable numeric summary."""

import argparse
from collections import Counter
import json
from pathlib import Path

if __package__:
    from .evidence import FULL_RESIDENCY_SECONDS, dist, full_residency, read
else:
    from evidence import FULL_RESIDENCY_SECONDS, dist, full_residency, read


def require(ok, message):
    if not ok:
        raise ValueError(message)


def native_epoch(rows):
    started, = [r for r in rows if r["kind"] == "process_started"]
    ended, = [r for r in rows if r["kind"] == "process_ended"]
    shutdown, = [r for r in rows if r["kind"] == "workshop_shutdown"]
    require(started["pid"] == shutdown["pid"] == ended["pid"] and ended["returncode"] == 0
            and started["seq"] < shutdown["seq"] < ended["seq"], "renderer exit incomplete")
    require(shutdown["timer_count"] == 0 and not shutdown["snapshot"]["active_timers"], "timer survived shutdown")
    snapshots = [r["snapshot"] for r in rows if r["kind"] in ("workshop_shutdown", "workshop_trace")]
    require(not any(s["dropped"] for s in snapshots), "native trace lost assignments")
    events = [e for s in snapshots for e in s["events"]]
    require([e["seq"] for e in events] == list(range(1, len(events) + 1)), "native sequence gap")
    stopped = set()
    for event in events:
        playback = event["playback_id"]
        require(playback not in stopped or event["event"] != "frame", "retired playback assigned a frame")
        if event["event"] in ("cancel", "complete"):
            stopped.add(playback)
    visual = [r for r in rows if r["kind"] == "workshop_visual"]
    acks = [r for r in rows if r["kind"] == "workshop_ack"]

    def key(r):
        return r["generation"], r["command_id"], tuple(r["stages"])

    vis = {key(r) for r in visual}
    complete = ["accepted", "started", "visual_committed", "completed"]
    valid = [complete[:i] for i in range(1, 5)] + [complete[:3] + ["interrupted"]]
    require(all(r["stages"] in valid for r in visual), "invalid or failed receipt chain")
    confirmed = {key(r) for r in acks}
    require(confirmed and confirmed <= vis, "Core receipt without native observation")
    # These turns gate speaking only. Core may already be speaking by the time
    # earlier thinking receipts arrive. Report the unconfirmed stages explicitly.
    missing = [r for r in visual if key(r) not in confirmed]
    for r in missing:
        require(r["operation"] in ("first", "after-core", "after-renderer", "final")
                and r["state"] == "thinking"
                and any(v["seq"] > r["seq"] and v["operation"] == r["operation"]
                        and v["generation"] == r["generation"] and v["state"] == "speaking"
                        and v["stages"][-1] == "completed" and key(v) in confirmed for v in visual),
                "unconfirmed stage without a verified speaking replacement")
    require(all(r["digest"] and 0 <= r["trace_seq"] <= len(events) for r in visual), "missing native image")
    generations = [r["generation"] for r in acks]
    require(generations == sorted(generations), "retired generation acknowledged after replacement")
    active = None
    retired = set()
    for r in acks:
        delivery = (r["generation"], r["command_id"])
        stage = r["stages"][-1]
        if delivery != active and stage == "accepted":
            retired.add(active)
            active = delivery
        require(delivery not in retired or stage == "interrupted", "superseded delivery acknowledged")
    committed = [r for r in visual if r["stages"][-1] in ("completed", "visual_committed")]
    require(all(r["trace_seq"] and events[r["trace_seq"]-1]["selection"] == r["player"]["selection"]
                for r in committed), "receipt pose disagrees with native assignment")
    poll = shutdown["poll"]
    require(poll["reads"] > 0 and poll["peak_in_flight"] == 1, "poll missing or overlapping")
    return dict(renderer_pid=started["pid"], exit_code=ended["returncode"], native_events=len(events),
                pose_digests=len({r["digest"] for r in committed}), poll=poll,
                stages=dict(Counter(r["stages"][-1] for r in acks)), correlated_stages=len(confirmed),
                unconfirmed_transient_stages=len(missing),
                duplicate_ack_rows=len(acks)-len(confirmed), ended_timers=shutdown["timer_count"],
                surface_resource_counts=sorted({r["resource_count"] for r in rows if "resource_count" in r}),
                webkit_service_counts=sorted({len(r["services"]) for r in rows if r["kind"] == "webkit_processes"}),
                renderer_peak_rss_mib=max((r["shell_peak_rss_mib"] for r in rows if "shell_peak_rss_mib" in r),
                                          default=None),
                cached_images=shutdown["snapshot"]["cached_images"],
                expression_images=shutdown["snapshot"]["expression_images"], trace_dropped=0)


def summarize(root):
    info = json.loads((root / "summary.json").read_text())
    require(info["status"] in ("short", "complete"), "partial run")
    log = read(root / "progress.jsonl")
    start, = [r for r in log if r["kind"] == "start"]
    end, = [r for r in log if r["kind"] == "measurement_end"]
    elapsed = end["elapsed_s"]
    require(elapsed == info["elapsed_s"] and start["seconds"] == info["requested_s"]
            and elapsed >= min(start["seconds"], FULL_RESIDENCY_SECONDS),
            "duration or end marker missing")
    require((info["status"] == "complete") == full_residency(elapsed), "full residency needs 1800 seconds")
    require(log[-1]["kind"] == "clean_exit" and log[-1]["host_exit"] == 0
            and log[-1]["remaining_owned_pids"] == [] and log[-1]["renderer_exits"] == [0, 0],
            "incomplete teardown")
    epochs = [native_epoch(read(root / name)) for name in ("first.jsonl", "second.jsonl")]
    samples = [r for r in log if r["kind"] == "sample"]
    require(samples and any(not r["visible"] for r in samples) and samples[-1]["visible"], "visibility coverage")
    require({r["processes"]["renderer"]["pid"] for r in samples} == {e["renderer_pid"] for e in epochs}
            and len({r["window_number"] for r in samples}) == 2, "unexpected panel or renderer count")
    require(len({r["processes"]["core"]["pid"] for r in samples}) == 2 and
            len({r["processes"]["host"]["pid"] for r in samples}) == 1, "unexpected Host/Core count")
    for r in samples:
        require(r["pet_panels"] == 1 and r["follow_timer"] and not r["dropped"], "panel, timer or trace anomaly")
    phases = {r["phase"]: r["duration_s"] for r in log if r["kind"] == "phase_end"}
    require(set(phases) == {"turns_interruption_manual_stop_reduce", "hidden", "core_restart", "final_turn"},
            "missing required stage")
    restart, = [r for r in log if r["kind"] == "renderer_restart_begin"]
    resumed, = [r for r in log if r["kind"] == "renderer_restart_end"]
    phases["renderer_restart"] = round(resumed["t_s"] - restart["t_s"], 3)
    times = [r["t_s"] for r in samples]
    require(times == sorted(times) and times[-1] >= min(start["seconds"], FULL_RESIDENCY_SECONDS)
            and abs(times[-1] - elapsed) < 1, "missing final measured sample")
    require(all(not r["active_timers"] for r in samples), "clip timer present during idle sample")
    require(all(r["selection"] == "待机" for r in samples), "stale selection in idle sample")

    return {**info, "measurement_start_utc": start["utc"], "teardown_utc": log[-1]["utc"],
            "panel_pt": [start["width"], start["height"]], "backing_scale": start["scale"],
            "phase_duration_s": phases, "epochs": epochs, "remaining_owned_processes": 0,
            **sample_metrics(samples, epochs, elapsed)}


def sample_metrics(samples, epochs, elapsed):
    def rss(selected, role):
        return dist([r["processes"][role]["rss_mib"] for r in selected])

    times = [r["t_s"] for r in samples]
    visible = [r for r in samples if r["visible"]]
    roles = ("renderer", "host", "core", "dsh")
    return {"samples": len(samples), "hidden_samples": len(samples)-len(visible),
            "largest_sample_gap_s": round(max(b-a for a,b in zip(times,times[1:])), 3),
            "rss_mib": {role: rss(samples, role) for role in roles},
            "cpu_pct": {role: dist([r["processes"][role]["cpu_pct"] for r in samples]) for role in roles},
            "distinct_sampled_pids": {role: len({r["processes"][role]["pid"] for r in samples}) for role in roles},
            "panel_count": sorted({r["pet_panels"] for r in samples}),
            "clip_timers_sampled": sorted({int(r["active_timers"]) for r in samples}),
            "early_visible_rss_mib": {role: rss([r for r in visible if 600 <= r["t_s"] <= 1200], role) for role in roles},
            "late_visible_rss_mib": {role: rss([r for r in visible if r["t_s"] >= elapsed-600], role) for role in roles},
            "visible_renderer_rss_by_10min": [rss([r for r in visible if t <= r["t_s"] < t+600], "renderer")
                                               for t in range(0, int(elapsed), 600)],
            "reads": sum(e["poll"]["reads"] for e in epochs),
            "mean_read_ms": round(sum(e["poll"]["total_ms"] for e in epochs) / sum(e["poll"]["reads"] for e in epochs), 3),
            "max_read_ms": round(max(e["poll"]["max_ms"] for e in epochs), 3),
            "trace_dropped": sum(s["dropped"] for s in samples)}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    print(json.dumps(summarize(cli.parse_args().directory), ensure_ascii=False, indent=2))
