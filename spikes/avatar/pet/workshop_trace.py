"""Verify bounded native image-assignment traces, independently of control polling."""

import math


EATING_DURATIONS_MS = (370, 360, 360, 3420)
EATING_BOUNDARIES_MS = (0, 370, 730, 1090)
EATING_TOTAL_MS = sum(EATING_DURATIONS_MS)
BOUNDARY_TOLERANCE_MS = 220
TOTAL_TOLERANCE_MS = 350
EXPRESSIONS = ("自然微笑", "平静", "惊讶", "害羞", "鼓腮", "闭眼轻笑", "认真", "委屈")


def _integer(value, name, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def _milliseconds(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be finite native milliseconds")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or value < 0:
        raise ValueError(f"{name} must be finite nonnegative native milliseconds")
    return value


def _snapshot(snapshot):
    if not isinstance(snapshot, dict):
        raise ValueError("snapshot must be an object")
    capacity = _integer(snapshot.get("capacity"), "capacity", 1)
    if _integer(snapshot.get("dropped"), "dropped"):
        raise ValueError("trace dropped events; a complete observation is required")
    events = snapshot.get("events")
    if not isinstance(events, list) or not events or len(events) > capacity:
        raise ValueError("events must be a nonempty list within the trace capacity")
    previous = None
    for row in events:
        if not isinstance(row, dict):
            raise ValueError("each trace event must be an object")
        seq = _integer(row.get("seq"), "event seq", 1)
        _integer(row.get("playback_id"), "playback_id", 1)
        at = _milliseconds(row.get("at_ms"), "event at_ms")
        _integer(row.get("frame"), "event frame")
        if row.get("event") not in ("frame", "complete", "cancel", "static"):
            raise ValueError("unknown trace event")
        for field in ("selection", "image_key"):
            if not isinstance(row.get(field), str) or not row[field]:
                raise ValueError(f"event {field} must be a nonempty string")
        if previous:
            if seq != previous["seq"] + 1:
                raise ValueError("trace sequence is duplicated, reordered or incomplete")
            if at < previous["at_ms"]:
                raise ValueError("native event time moved backwards")
        previous = row
    captured = _milliseconds(snapshot.get("captured_at_ms"), "captured_at_ms")
    if captured < events[-1]["at_ms"]:
        raise ValueError("snapshot was captured before its last event")
    for field in ("cached_images", "expression_images"):
        _integer(snapshot.get(field), field)
    # NSNumber's Boolean encoding is also used for this zero-or-one timer count.
    active = snapshot.get("active_timers")
    if isinstance(active, bool):
        active = int(active)
    _integer(active, "active_timers")
    return events, captured, active


def _settled(snapshot, active, selection):
    state = snapshot.get("state")
    expected = {"selection": selection, "frame": 0, "playing": False}
    if (not isinstance(state, dict) or state != expected
            or type(state.get("frame")) is not int or state.get("playing") is not False
            or active != 0):
        raise ValueError(f"expected settled state {expected} with no active timer")


def _start(events):
    starts = [index for index, row in enumerate(events)
              if row["event"] == "frame" and row["selection"] == "休闲" and row["frame"] == 0]
    if len(starts) != 1:
        raise ValueError("expected exactly one eating playback starting at frame 0")
    index = starts[0]
    if any(row["event"] != "static" for row in events[:index]):
        raise ValueError("trace contains another playback before eating")
    return index, events[index]


def _near(actual, expected, tolerance, description):
    if abs(actual - expected) > tolerance:
        raise ValueError(
            f"{description}: expected {expected} ms +/- {tolerance}, observed {actual:.3f} ms"
        )


def verify_eating(snapshot, expected_keys=None):
    """Require one complete four-frame eating clip and return native measured timings.

    The start is the native assignment of frame 0, never a Python send/receive time.
    Boundary tolerance is 220 ms and completion tolerance is 350 ms. Individual
    holds are checked too, so opposing boundary errors cannot conceal a short frame.
    Optional expected_keys must contain the four verified asset routes in order.
    """
    events, captured, active = _snapshot(snapshot)
    index, first = _start(events)
    playback = events[index:]
    if (len(playback) != 5 or [row["event"] for row in playback] != ["frame"] * 4 + ["complete"]
            or any(row["playback_id"] != first["playback_id"] for row in playback)):
        raise ValueError("eating must contain four frames and one completion with the same playback_id")
    frames, complete = playback[:4], playback[4]
    if ([row["frame"] for row in frames] != [0, 1, 2, 3]
            or any(row["selection"] != "休闲" for row in frames)):
        raise ValueError("eating frames must occur exactly once in order 0, 1, 2, 3")
    if (complete["selection"], complete["frame"], complete["image_key"]) != ("待机", 0, "portrait"):
        raise ValueError("eating completion must assign the idle portrait at frame 0")
    if expected_keys is not None:
        if (not isinstance(expected_keys, (list, tuple)) or len(expected_keys) != 4
                or any(not isinstance(key, str) or not key for key in expected_keys)):
            raise ValueError("expected_keys must contain four nonempty asset routes")
        if [row["image_key"] for row in frames] != list(expected_keys):
            raise ValueError("eating image routes do not match the verified four-frame order")
    _settled(snapshot, active, "待机")
    measured = []
    for frame, expected_duration in enumerate(EATING_DURATIONS_MS):
        boundary = playback[frame]["at_ms"] - first["at_ms"]
        duration = playback[frame + 1]["at_ms"] - playback[frame]["at_ms"]
        if duration <= 0:
            raise ValueError(f"frame {frame} has a nonpositive hold duration")
        _near(boundary, EATING_BOUNDARIES_MS[frame], BOUNDARY_TOLERANCE_MS, f"frame {frame} boundary")
        hold_tolerance = TOTAL_TOLERANCE_MS if frame == 3 else BOUNDARY_TOLERANCE_MS
        _near(duration, expected_duration, hold_tolerance, f"frame {frame} hold")
        measured.append({
            "frame": frame, "image_key": playback[frame]["image_key"],
            "boundary_ms": round(boundary, 3), "expected_boundary_ms": EATING_BOUNDARIES_MS[frame],
            "duration_ms": round(duration, 3), "expected_duration_ms": expected_duration,
        })
    total = complete["at_ms"] - first["at_ms"]
    _near(total, EATING_TOTAL_MS, TOTAL_TOLERANCE_MS, "eating total")
    return {
        "evidence": "native_image_assignment", "playback_id": first["playback_id"],
        "frames": measured, "total_ms": round(total, 3), "expected_total_ms": EATING_TOTAL_MS,
        "boundary_tolerance_ms": BOUNDARY_TOLERANCE_MS, "total_tolerance_ms": TOTAL_TOLERANCE_MS,
        "image_keys_verified": expected_keys is not None, "active_timers": active,
        "captured_at_ms": captured,
    }


def verify_interruption(snapshot, replacement="惊讶"):
    """Require cancellation, a different static selection, and no stale assignments.

    The observation must extend at least 4510 native milliseconds beyond the first
    eating assignment. This verifies image assignment and timer cleanup; it does
    not establish compositor presentation or physical-display appearance.
    """
    if replacement == "待机":
        replacement_key = "portrait"
    elif replacement in EXPRESSIONS:
        replacement_key = f"expression/{EXPRESSIONS.index(replacement)}"
    else:
        raise ValueError("replacement must be an audited expression or 待机")
    events, captured, active = _snapshot(snapshot)
    index, first = _start(events)
    playback = events[index:]
    cancelled = [i for i, row in enumerate(playback) if row["event"] == "cancel"]
    if len(cancelled) != 1:
        raise ValueError("expected exactly one eating cancellation")
    cancel_index = cancelled[0]
    frames = playback[:cancel_index]
    cancel = playback[cancel_index]
    if (not 1 <= len(frames) <= 4 or any(row["event"] != "frame" for row in frames)
            or [row["frame"] for row in frames] != list(range(len(frames)))
            or any(row["selection"] != "休闲" for row in frames)
            or any(row["playback_id"] != first["playback_id"] for row in frames + [cancel])):
        raise ValueError("cancelled eating must have one ordered frame prefix and the same playback_id")
    if (cancel["selection"], cancel["frame"], cancel["image_key"]) != (
        "休闲", frames[-1]["frame"], frames[-1]["image_key"]
    ):
        raise ValueError("cancellation does not identify the last assigned eating frame")
    after = playback[cancel_index + 1:]
    if len(after) != 1:
        raise ValueError("expected one static replacement and no later assignments from any playback")
    static = after[0]
    if (static["event"], static["selection"], static["frame"], static["image_key"]) != (
        "static", replacement, 0, replacement_key
    ) or static["playback_id"] == first["playback_id"]:
        raise ValueError("replacement must assign the requested static image with a new playback_id")
    observed = captured - first["at_ms"]
    if observed < EATING_TOTAL_MS:
        raise ValueError("interruption observation ended before the original 4510 ms eating deadline")
    _settled(snapshot, active, replacement)
    return {
        "evidence": "native_image_assignment", "playback_id": first["playback_id"],
        "replacement_playback_id": static["playback_id"], "replacement": replacement,
        "cancelled_at_ms": round(cancel["at_ms"] - first["at_ms"], 3),
        "observed_ms": round(observed, 3), "replacement_held_ms": round(captured - static["at_ms"], 3),
        "active_timers": active,
    }
