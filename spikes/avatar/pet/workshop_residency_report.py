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


def historical_receipts(rows):
    """A1/A3 logged only native stages and successful Core replies."""
    visual = [r for r in rows if r["kind"] == "workshop_visual"]
    acks = [r for r in rows if r["kind"] == "workshop_ack"]

    def delivery(r):
        return (r["generation"], r["command_id"], r["operation"])

    def stage(r):
        return (*delivery(r), tuple(r["stages"]))

    observed = {stage(r) for r in visual}
    confirmed = {stage(r) for r in acks}
    require(confirmed <= observed, "Core receipt without native observation")
    known = {delivery(r): r for r in acks}
    missing = []
    for r in visual:
        if stage(r) not in confirmed:
            ack = known.get(delivery(r), {})
            missing.append(dict(seq=r["seq"], generation=r["generation"], command_id=r["command_id"],
                                operation=r["operation"], core_epoch=ack.get("core_epoch"),
                                turn_id=ack.get("turn_id"), stages=r["stages"]))
    return dict(evidence="historical", native_stages=len(visual), core_ack_responses=len(acks),
                correlated_stages=len(confirmed), duplicate_ack_rows=len(acks)-len(confirmed),
                unconfirmed=missing, send_attempts=None, core_rejections=None, local_terminations=None,
                pending_stages=None, unfinished_attempts=None)


def receipt_counts(rows):
    """One ledger per renderer epoch. An attempt and a logical stage have distinct identities."""
    entries = {}
    acknowledgments = []
    progress = {}
    rejected, ended, retryable = Counter(), Counter(), Counter()
    for r in rows:
        kind = r["kind"]
        if kind not in ("workshop_visual", "workshop_attempt", "workshop_ack", "workshop_rejected",
                        "workshop_retryable", "workshop_local_end"):
            continue
        key = (r["core_epoch"], r["generation"], r["command_id"], r["operation"], r["turn_id"], tuple(r["stages"]))
        if kind == "workshop_visual":
            previous = progress.get(key[:-1], ())
            chain = key[-1]
            require(chain and chain[:len(previous)] == previous and key not in entries,
                    "duplicate or conflicting native stage")
            progress[key[:-1]] = chain
            entries[key] = dict(seq=r["seq"], attempts={}, local_end=None)
            continue
        require(key in entries, "delivery evidence without native observation")
        entry = entries[key]
        attempts = entry["attempts"]
        if kind == "workshop_local_end":
            require(not entry["local_end"] and r.get("reason"), "invalid local termination")
            entry["local_end"] = r["reason"]
            ended[r["reason"]] += 1
            # A bridge-side fence is a direct reply to the current attempt.
            if r["reason"] in ("retired_window", "stale_binding"):
                require(attempts, "bridge fence without attempt")
                attempts[max(attempts)].add(kind)
            continue
        n = r["attempt"]
        if kind == "workshop_attempt":
            require(not entry["local_end"] and n == len(attempts) + 1 and n <= 3,
                    "attempt out of bounds or after local termination")
            if attempts:
                require("workshop_retryable" in attempts[n-1] and "workshop_rejected" not in attempts[n-1],
                        "retry without transient failure")
            attempts[n] = set()
            continue
        require(n in attempts and kind not in attempts[n], "result without matching attempt")
        if kind in ("workshop_rejected", "workshop_ack"):
            require(attempts[n].isdisjoint(("workshop_rejected", "workshop_ack")), "conflicting Core results")
        attempts[n].add(kind)
        if kind == "workshop_ack":
            acknowledgments.append((key, r["seq"]))
        else:
            require(r.get("reason"), "outcome missing reason")
            (rejected if kind == "workshop_rejected" else retryable)[r["reason"]] += 1

    direct = {key for key, seq in acknowledgments}
    classified = Counter()
    for key, entry in entries.items():
        if key in direct:
            outcome = "confirmed"
        elif any("workshop_rejected" in responses for responses in entry["attempts"].values()):
            outcome = "rejected"
        elif entry["local_end"]:
            outcome = "local_end"
        # A later cumulative response for the exact issued command can cover
        # a native prefix. Count the covered stage separately from the response.
        elif any(other[:-1] == key[:-1] and other[-1][:len(key[-1])] == key[-1]
                 and seq > entry["seq"] for other, seq in acknowledgments):
            outcome = "cumulative_only"
        else:
            outcome = "pending"
        classified[outcome] += 1
    return dict(native_stages=len(entries), send_attempts=sum(len(e["attempts"]) for e in entries.values()),
                core_ack_responses=len(acknowledgments), correlated_stages=len(direct),
                duplicate_ack_rows=len(acknowledgments)-len(direct), cumulative_only_stages=classified["cumulative_only"],
                core_rejections=dict(rejected), local_terminations=dict(ended), retryable_failures=dict(retryable),
                stage_outcomes=dict(classified), pending_stages=classified["pending"],
                unfinished_attempts=sum(not outcomes for e in entries.values()
                                                               for outcomes in e["attempts"].values()))


def native_epoch(rows, *, historical=False):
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

    if historical:
        counts = historical_receipts(rows)
        require(not counts["unconfirmed"], "unconfirmed legacy stages; inspect with --historical-receipts")
    else:
        counts = receipt_counts(rows)
        require(not counts["pending_stages"] and not counts["unfinished_attempts"], "unsettled native delivery")
    complete = ["accepted", "started", "visual_committed", "completed"]
    valid = [complete[:i] for i in range(1, 5)] + [complete[:3] + ["interrupted"]]
    require(all(r["stages"] in valid for r in visual), "invalid or failed receipt chain")
    require(acks and all(r["digest"] and 0 <= r["trace_seq"] <= len(events) for r in visual),
            "missing Core confirmation or native image")
    generations = [r["generation"] for r in acks]
    require(generations == sorted(generations), "retired generation acknowledged after replacement")
    committed = [r for r in visual if r["stages"][-1] in ("completed", "visual_committed")]
    require(all(r["trace_seq"] and events[r["trace_seq"]-1]["selection"] == r["player"]["selection"]
                for r in committed), "receipt pose disagrees with native assignment")
    poll = shutdown["poll"]
    require(poll["reads"] > 0 and poll["peak_in_flight"] == 1, "poll missing or overlapping")
    return dict(renderer_pid=started["pid"], exit_code=ended["returncode"], native_events=len(events),
                pose_digests=len({r["digest"] for r in committed}), poll=poll,
                stages=dict(Counter(r["stages"][-1] for r in acks)), **counts,
                ended_timers=shutdown["timer_count"],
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
            and elapsed >= start["seconds"],
            "duration or end marker missing")
    require((info["status"] == "complete") == full_residency(elapsed), f"full residency needs {FULL_RESIDENCY_SECONDS} seconds")
    require(log[-1]["kind"] == "clean_exit" and log[-1]["host_exit"] == 0
            and log[-1]["remaining_owned_pids"] == [] and log[-1]["renderer_exits"] == [0, 0],
            "incomplete teardown")
    epochs = []
    for name in ("first.jsonl", "second.jsonl"):
        rows = read(root / name)
        legacy = not any(r["kind"] == "workshop_attempt" or
                         (r["kind"] == "workshop_visual" and "core_epoch" in r) for r in rows)
        epochs.append(native_epoch(rows, historical=legacy))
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
    require(times == sorted(times) and times[-1] >= start["seconds"]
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
    span = min(600, elapsed / 3)
    visible = [r for r in samples if r["visible"]]
    roles = ("renderer", "host", "core", "dsh")
    return {"samples": len(samples), "hidden_samples": len(samples)-len(visible),
            "largest_sample_gap_s": round(max(b-a for a,b in zip(times,times[1:])), 3),
            "rss_mib": {role: rss(samples, role) for role in roles},
            "cpu_pct": {role: dist([r["processes"][role]["cpu_pct"] for r in samples]) for role in roles},
            "distinct_sampled_pids": {role: len({r["processes"][role]["pid"] for r in samples}) for role in roles},
            "panel_count": sorted({r["pet_panels"] for r in samples}),
            "clip_timers_sampled": sorted({int(r["active_timers"]) for r in samples}),
            "early_visible_rss_mib": {role: rss([r for r in visible if span <= r["t_s"] < 2 * span], role) for role in roles},
            "late_visible_rss_mib": {role: rss([r for r in visible if r["t_s"] >= elapsed-span], role) for role in roles},
            "visible_renderer_rss_by_10min": [rss([r for r in visible if t <= r["t_s"] < t+600], "renderer")
                                               for t in range(0, int(elapsed), 600)],
            "reads": sum(e["poll"]["reads"] for e in epochs),
            "mean_read_ms": round(sum(e["poll"]["total_ms"] for e in epochs) / sum(e["poll"]["reads"] for e in epochs), 3),
            "max_read_ms": round(max(e["poll"]["max_ms"] for e in epochs), 3),
            "trace_dropped": sum(s["dropped"] for s in samples)}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("directory", nargs="?", type=Path)
    source.add_argument("--historical-receipts", nargs="+", type=Path, metavar="JSONL",
                        help="inspect pre-A4 renderer logs, including stages without a recorded response")
    args = cli.parse_args()
    report = ({p.name: historical_receipts(read(p)) for p in args.historical_receipts}
              if args.historical_receipts else summarize(args.directory))
    print(json.dumps(report, ensure_ascii=False, indent=2))
