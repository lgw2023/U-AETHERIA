"""Strict extraction records and request-local participant aliases."""
import json


def require(ok):
    if not ok:
        raise ValueError("invalid_record")


def exact(obj, *names):
    require(type(obj) is dict and obj.keys() == set(names))


def record(raw, schema):
    def unique(items):
        obj = dict(items)
        require(len(obj) == len(items))
        return obj

    require(type(raw) is str and 0 < len(raw) <= 8000)
    obj = json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: require(False))
    require(type(obj) is dict and obj.get("schema") == schema)
    return obj


def string(value):
    require(type(value) is str and value.strip() and "\0" not in value)
    value.encode("utf-8")
    return value


ROLE_SCHEMA = "semantic_roles_v1"
EXTERNAL_IDS = frozenset(f"p{i}" for i in range(1, 17))


def subject_reference(value, quote, bindings, source_id, *, message_level=False):
    """Request-local aliases never establish persistent identity."""
    if value in ("owner", "character"):
        return value
    exact(value, "external_id", "mention")
    key, mention = string(value["external_id"]), string(value["mention"])
    require(key in EXTERNAL_IDS and len(mention) <= 80)
    # A batch cites a whole message, never a particular occurrence. The
    # reviewer still binds each alias, and two aliases may not share a name.
    require(mention in quote and (message_level or quote.find(mention) == quote.rfind(mention)))
    binding = (source_id, mention)
    require(bindings.setdefault(key, binding) == binding)
    require(sum(known == binding for known in bindings.values()) == 1)
    return key
