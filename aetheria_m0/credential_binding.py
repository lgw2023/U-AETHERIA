"""Non-secret identity of the single Keychain item loaded for an owned Host."""
from contextlib import closing
from hashlib import sha256
import json
import os
import sqlite3
from urllib.parse import urlsplit

SQLITE_FLAG = "AETHERIA_KEYCHAIN_SQLITE_FLAG"
BINDING = "AETHERIA_KEYCHAIN_TARGET"
SELECTION = "AETHERIA_KEYCHAIN_SELECTION"
REVIEWED_REVISION = "AETHERIA_KEYCHAIN_REVISION"
GENERATION = "AETHERIA_KEYCHAIN_GENERATION"


def messages_url(endpoint):
    return endpoint.removesuffix("/v1") + "/v1/messages"


def target(scope, route):
    address = urlsplit(messages_url(route["endpoint"]))
    port = address.port
    authority = address.hostname
    if port is not None and port != (443 if address.scheme == "https" else 80):
        authority += f":{port}"
    return {**scope, "messages_url": f"{address.scheme}://{authority}{address.path}",
            "provider": route["provider"], "credential_ref": route["credential_ref"]}


def database_scope(directory):
    with closing(sqlite3.connect((directory/"core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        owner = db.execute("SELECT id FROM owners WHERE local_slot=1").fetchone()
    return dict(owner_id=owner[0] if owner else None, host_id=sha256(os.fsencode(directory.resolve())).hexdigest())


def available(route, scope=None):
    # A transient desktop key cannot follow a service edit to another recipient.
    if os.getenv("AETHERIA_SESSION_BYOK") == "1" and route["credential_ref"] == "AETHERIA_DIALOGUE_KEY":
        if route["endpoint"] != "https://api.deepseek.com/anthropic" or route["provider"] != "deepseek-official":
            return False
    if BINDING in os.environ:
        try:
            if not scope or json.loads(os.environ[BINDING]) != target(scope, route):
                return False
        except (ValueError, TypeError):
            return False
    return bool(os.environ.get(route["credential_ref"], "").strip())


def loaded(scope):
    if BINDING not in os.environ:
        return {}
    try:
        binding = json.loads(os.environ[BINDING])
        ready = all(binding[k] == v for k, v in scope.items()) and bool(os.environ.get(binding["credential_ref"]))
    except (KeyError, TypeError, ValueError):
        ready = False
    return {"credential_source": "keychain", "credential_loaded": ready}
