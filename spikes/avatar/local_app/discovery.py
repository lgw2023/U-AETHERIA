"""Prepare a scoped discovery edit while the native starter owns host.lock."""
from pathlib import Path
from uuid import uuid4

from aetheria_m0 import discovery_credentials as config
from aetheria_m0.credential_binding import database_scope

STALE = "发现服务或资料已变化，请重新连接并核对。"


def selected(state, provider, model):
    identity = config.target(database_scope(state), provider)
    return dict(target=identity, account=config.account(identity), model=config.model_for(provider, model))


def read(state):
    try:
        return config.managed_record(state, database_scope(state))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def handoff(row, reply):
    if (reply.get("state") == "ok" and reply.get("generation") == row["generation"]
            and config.valid_key(reply.get("key"))):
        return {k: row[k] for k in ("target", "revision", "generation")} | {"key": reply.pop("key")}
    return None


def stage(state, choice, operation, previous, save):
    row = read(state)
    identity, model = (choice[k] for k in ("target", "model"))
    revision = uuid4().hex
    if operation == "configure":
        generation = (previous if row and row["target"] == identity and row["generation"] == previous
                      and row["state"] in ("present", "pending") else "")
        phase = "present" if generation else "missing"
        if row and row["target"] == identity and row["model"] == model and row["state"] == phase and row["generation"] == generation:
            return row
    else:
        generation = revision if operation == "save" else ""
        phase = "pending"
    row = dict(target=identity, model=model, revision=revision, state=phase, generation=generation)
    # This first durable write makes the old recipient unusable, even with an older
    # Core. The second document and native generation must agree before key loading.
    save(Path(state), config.config_for(row), config.CONFIG)
    save(Path(state), row, config.MANAGED)
    return row


def finish(state, pending, operation, result, save):
    if read(state) != pending:
        raise ValueError(STALE)
    if result != "ok":
        return pending
    row = {**pending, "state": "present" if operation == "save" else "missing"}
    save(Path(state), row, config.MANAGED)
    return row
