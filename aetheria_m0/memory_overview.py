"""Private Mac overview. Only current-scope facts leave Core."""

import sqlite3

from . import memory_api
from .identity import Rejected, valid_id


METHOD = "memory_overview"
FIELDS = {"owner_id", "character_id", "conversation_id", "stamp", "core_generation"}

TEXT_CONNECTIONS = {
    "sdk_ready", "authenticating", "streaming", "completed", "authentication", "model_unavailable",
    "rate_limit", "timeout", "disconnected", "connection_lost", "context_invalidated", "user",
    "credential_source_mismatch", "route_disabled_or_changed",
}


def text_status(core):
    if not core.live:
        return {"state": "synthetic_ready" if core.runtime_state == "ready" else "synthetic_unavailable"}
    disk, _, state, remaining, can_send = core.settings.runtime_status()
    if disk and not disk.enabled and state not in ("applying", "configuration_changed"):
        state = disk.state
    if state == "ready" and core.connection in TEXT_CONNECTIONS:
        state = core.connection
    if state in {"ready", "sdk_ready", "streaming", "completed", "authenticating", "context_invalidated", "user"}:
        if not remaining:
            state = "exhausted"
        elif not can_send:
            state = "unavailable"
    return {"state": state}


def cognition_status(core, scope, result):
    config, binding = memory_api.inspect_configuration(core.config.state, core.settings.scope)
    result["discovery"] = {key: config[key] for key in ("credential_state", "source")}
    state = core.continuous.status_metadata(scope, binding)
    result["cognition"] = {key: state[key] for key in ("mode", "pending")}
    grant = state["full_message_api"]["state"]
    result["discovery_grant"] = {"state": grant}
    if state["full_message_api"].get("batch"):
        budget = state["full_message_api"]["batch"]
        result["discovery_grant"].update(remaining=max(0, budget["limit"]-budget["used"]), daily=True)
    elif state["full_message_api"].get("unlimited"):
        result["discovery_grant"]["unlimited"] = True
    elif grant in ("authorized", "exhausted"):
        result["discovery_grant"].update(remaining=max(0, state["maximum"] - state["used"]),
                                         expires_at=state["expires_at"])


def proactive_status(proactive, scope, stamp, result):
    now = proactive.clock()
    settings = proactive.settings(scope)
    enabled = settings["enabled"]
    paused = settings["paused_until"]
    due = settings["next_due"]
    result["proactive"] = {
        "state": "paused" if enabled and paused and paused > now else "enabled" if enabled else "off",
        "paused_until": paused if enabled and paused and paused > now else None,
        "next_at": max(due, paused or 0) if enabled and due is not None else None,
    }
    state, row, _ = proactive.checked_followup(scope, stamp, now, metadata_only=True)
    result["followup"] = {"state": state, "remaining": 1 if state == "waiting" else 0}
    if row is not None and state != "invalid":
        result["followup"]["expires_at"] = row["expires_at"]
    plan = proactive.auto_followup.status(scope, True, stamp, now, summary=True)
    result["auto_followup"] = plan or {"state": "none"}


def project(core, request):
    if (request.keys() - {"id", "method"} != FIELDS
            or not all(valid_id(request[key]) for key in ("owner_id", "character_id", "conversation_id",
                                                        "core_generation"))
            or not isinstance(request["stamp"], list) or len(request["stamp"]) != 3
            or any(type(value) is not int or not 1 <= value < 2**63 for value in request["stamp"])):
        raise Rejected("invalid_request")
    if request["owner_id"] != core.store.identity.owner_id:
        raise Rejected("stale_owner")
    if request["core_generation"] != core.generation:
        raise Rejected("stale_binding")
    scope = core.request_scope(request)
    active, stamp, names = core.proactive.target(scope)
    if not active:
        raise Rejected("archived")
    if list(stamp) != request["stamp"]:
        raise Rejected("version_conflict")

    result = dict(names)
    # Each group may fail independently. Keep the facts already verified.
    try:
        result["text"] = text_status(core)
    except (sqlite3.Error, OSError):
        pass
    try:
        cognition_status(core, scope, result)
    except (sqlite3.Error, Rejected):
        pass
    try:
        proactive_status(core.proactive, scope, stamp, result)
    except (sqlite3.Error, Rejected):
        pass
    return result
