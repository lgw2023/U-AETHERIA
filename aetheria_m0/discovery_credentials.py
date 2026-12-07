"""Non-secret discovery configuration and the private launch handoff."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

from .full_message_claim import PURPOSE

PROVIDERS = {
    "dashscope": ("https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
                  "huawei_dashscope", "deepseek-v4.1-flash", 4096),
    "openai": ("https://api.openai.com/v1/responses", "OPENAI_API_KEY", "gpt-6.2-sol", 4096),
}
CONFIG = "memory-api.json"
MANAGED = "memory-api-managed.json"
FD = "AETHERIA_DISCOVERY_PIPE_FD"
MAX_RECORD = 4096


def model_for(provider, value=None):
    default = PROVIDERS[provider][2]
    model = default if value is None else value
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,95}", model):
        raise ValueError("invalid discovery model")
    return model


def target(scope, provider):
    url, ref, _, _ = PROVIDERS[provider]
    return {**scope, "purpose": PURPOSE, "provider": provider, "messages_url": url, "credential_ref": ref}


def account(identity):
    return sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def valid_key(value):
    return isinstance(value, str) and re.fullmatch(r"[!-~]{1,2048}", value) is not None


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def read_config(path, *, private=False):
    if not os.path.lexists(path):
        return None
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK) if private else os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or (private and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
            raise ValueError("invalid discovery configuration")
        raw = stream.read(MAX_RECORD + 1)
    if len(raw) > MAX_RECORD:
        raise ValueError("invalid discovery configuration")
    record = json.loads(raw)
    if not isinstance(record, dict):
        raise ValueError("invalid discovery configuration")
    return record


def managed_mode(state, config=None):
    state = Path(state)
    if os.path.lexists(state / MANAGED):
        return True
    try:
        cfg = read_config(state / CONFIG) if config is None else config
        return "managed_revision" in (cfg or {})
    except (OSError, ValueError, RecursionError):
        return False


def managed_record(state, scope):
    state = Path(state)
    cfg = read_config(state / CONFIG, private=True)
    row = read_config(state / MANAGED, private=True)
    if not cfg or not row or set(row) != {"revision", "target", "model", "state", "generation"}:
        raise ValueError("incomplete managed discovery configuration")
    identity = target(scope, cfg["provider"])
    if (not all(isinstance(value, str) and value for value in scope.values()) or
            cfg != config_for(row) or row["target"] != identity or
            model_for(cfg["provider"], row["model"]) != row["model"] or
            not valid_id(row["revision"]) or row["state"] not in ("present", "missing", "pending") or
            not (valid_id(row["generation"]) or
                 (row["state"] in ("pending", "missing") and row["generation"] == "")) or
            (row["state"] == "missing" and row["generation"])):
        raise ValueError("managed discovery target mismatch")
    return row


def config_for(row):
    # Older Cores reject this explicit mode marker and cannot fall back to an environment key.
    return dict(provider=row["target"]["provider"], model=row["model"], managed_revision=row["revision"])


def selection_snapshot(state):
    """Detect both documents changing between review, stop, and commit."""
    records = []
    for name in (CONFIG, MANAGED):
        try:
            records.append(read_config(Path(state) / name))
        except (OSError, ValueError, RecursionError):
            # A malformed file can be replaced only after a fresh review of its current revision.
            info = (Path(state) / name).lstat()
            records.append([info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size])
    return records


@contextmanager
def launch_pipe(secret):
    if secret is None:
        yield {}, (), None
        return
    wire = json.dumps(secret, separators=(",", ":")).encode()
    if len(wire) > MAX_RECORD:
        raise ValueError("invalid discovery handoff")
    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, "wb") as stream:
            # The receiver reads only this bounded record after spawn.
            yield {FD: str(reader)}, (reader,), (stream, wire)
    finally:
        os.close(reader)


def deliver(handoff):
    if handoff:
        stream, wire = handoff
        stream.write(wire)
        stream.close()


def take_handoff():
    fd = os.environ.pop(FD, None)
    if fd is None:
        return None
    try:
        with os.fdopen(int(fd), "rb") as stream:
            raw = stream.read(MAX_RECORD + 1)
        value = json.loads(raw)
        if (len(raw) <= MAX_RECORD and isinstance(value, dict) and
                set(value) == {"revision", "target", "generation", "key"} and
                valid_id(value["revision"]) and valid_id(value["generation"]) and valid_key(value["key"])):
            return value
    except (OSError, ValueError, RecursionError):
        pass
    return None
