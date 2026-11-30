"""Prepare a Keychain target from the current Core review. All files here are non-secret."""
from contextlib import closing, contextmanager
import fcntl
from hashlib import sha256
import json
from pathlib import Path
import plistlib
import sqlite3

from aetheria_m0.credential_binding import database_scope, target
from aetheria_m0.service_settings import document, encode

STALE = "资料、草稿或配置已改变。请重新连接并离线核对，草稿已保留。"


def checked(profile):
    core, ui = Path(profile["core"]), Path(profile["ui"])
    scope = database_scope(core)
    form = ui / "service-{host_id}-{owner_id}.plist".format(**scope)
    if not form.exists():
        raise ValueError("请先在「文字服务…」保存草稿并离线核对")
    with form.open("rb") as stream:
        record = plistlib.load(stream)
    key = record.get("review_key")
    if not key or record.get("pending"):
        raise ValueError("请先完成当前草稿的离线核对")
    _, draft = document(record["draft"])
    path = core / "live-route.json"
    raw = path.read_bytes() if path.exists() else None
    with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
        fields = {**scope, "key":key}
        receipt = db.execute("""SELECT result FROM service_operations WHERE owner_id=:owner_id
            AND host_id=:host_id AND method='service_review' AND request_key=:key""", fields).fetchone()
        serial, = db.execute("""SELECT coalesce(max(serial),0) FROM service_operations WHERE owner_id=:owner_id
            AND host_id=:host_id AND json_extract(result,'$.target_revision') IS NOT NULL""", fields).fetchone()
    revision = f"{serial}.{sha256(raw).hexdigest() if raw is not None else 'unconfigured'}"
    review = json.loads(receipt[0]) if receipt else {}
    identity = target(scope, draft.public)
    if (review.get("state") != "reviewed" or review.get("revision") != revision or
            review.get("grant") != draft.grant or review["review"].get("credential_target") != identity):
        raise ValueError(STALE)
    if raw:
        applied = json.loads(raw)
        if applied["enabled"] and target(scope, applied) != identity:
            raise ValueError("请先在「文字服务…」停用当前接收方，再离线核对新目标")
    return dict(target=identity, account=sha256(encode(identity)).hexdigest(), revision=revision,
                reviewed_source=review["review"]["credential_source"],
                reviewed_available=review["review"]["credential_available"],
                review_key=key, core_generation=review.get("core_generation"), service=draft.public["service"], draft=record["draft"])


@contextmanager
def disconnected(core):
    # Host owns the same advisory lock for its entire lifetime, including Core cleanup.
    with (Path(core)/"host.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("此资料已有运行中的 Host，请核对连接归属")
        yield


def selection(profile):
    path = Path(profile["ui"])/"credential-selection.json"
    if not path.exists():
        return None
    selected = json.loads(path.read_bytes())
    identity = selected["target"]
    if (target(database_scope(Path(profile["core"])), selected["draft"]) != identity or
            sha256(encode(identity)).hexdigest() != selected["account"]):
        raise ValueError(STALE)
    return selected


def reconciliation(journal, status, generation, stamp):
    if not journal:
        return ""
    if status not in ("ok", "missing"):
        return "上次操作结果暂不可读"
    if status == "ok" and generation == journal["id"]:
        # A later writer may have journaled an intent and exited before touching Keychain.
        return "上次操作已完成"
    if journal["operation"] == "remove" and status == "missing":
        if stamp == journal["id"]:
            return "上次操作已完成"
        return "当前缺少凭据，上次操作记录已被后续代次替代"
    if generation == journal["previous"]:
        return "上次操作部分完成，已保留草稿"
    return "上次操作已被后续修改替代"


def mutation_stamp(core, account, probe):
    name = ("credential-probe-" if probe else "credential-local-") + account + ".json"
    path = Path(core)/name
    return name, json.loads(path.read_bytes())["id"] if path.exists() else ""
