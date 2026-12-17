"""Verify structure and authority against exactly one immutable admitted archive.

The sender classifies meanings. A matching citation proves provenance only.
"""
import json
from dataclasses import dataclass
from types import MappingProxyType

from .utterance import Projection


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


@dataclass(frozen=True)
class Evidence:
    role: str
    text: str


def evidence(current, archive):
    # Numbering is shared with the wire prompt. IDs have no meaning outside
    # this witness. Core separately checks every dependency at settlement.
    marker = archive["grounding"]
    exact(marker, "schema", "nonce", "delivery")
    require(marker["schema"] == "grounded_reply_v1" and marker["delivery"] in (None, "original", "shortened"))
    nonce = string(marker["nonce"])
    require(len(nonce) == 16 and bytes.fromhex(nonce).hex() == nonce)
    rows = [Evidence("owner", string(current))]
    for turn in archive["turns"]:
        for entry in turn["entries"]:
            require(entry["role"] in ("user", "assistant"))
            rows.append(Evidence(entry["role"], entry["text"]))
    for item in archive.get("memory", ()):
        rows.append(Evidence("memory", item["content"]))
    for item in archive.get("persona", ()):
        rows.extend(Evidence("profile", item[k]) for k in ("value", "scene"))
    for key in ("display_name", "description"):
        if value := archive.get("identity", {}).get(key):
            rows.append(Evidence("profile", value))
    return MappingProxyType({f"{nonce}.{i}": row for i, row in enumerate(rows)})


class GroundedReview:
    """Invalid records produce no publishable message, including partial claims."""
    def __init__(self, current, archive):
        self.sources = evidence(current, archive)
        self.complete = None
        if archive["grounding"]["delivery"] == "original" and archive["turns"]:
            entries = archive["turns"][-1]["entries"]
            if [e["role"] for e in entries] == ["user", "assistant"]:
                self.complete = list(self.sources)[sum(len(t["entries"]) for t in archive["turns"])]

    def project(self, raw):
        try:
            text = self.verify(record(raw, "grounded_reply_v1"))
            return Projection(text, text)
        except (ValueError, TypeError, KeyError, RecursionError):
            return Projection("")

    def verify(self, obj):
        exact(obj, "schema", "reply", "speech_act", "uncertainty_flag", "claims", "cited_evidence_ids")
        text = string(obj["reply"])
        require(not any(key in text for key in self.sources))
        # A nested wire object is never a deliverable text field.
        try:
            nested = json.loads(text)
        except ValueError:
            nested = None
        require(not isinstance(nested, (dict, list)))
        require(type(obj["uncertainty_flag"]) is bool)
        require(obj["speech_act"] in ("answer", "empathize", "clarify", "correct_self", "acknowledge_quiet"))
        cited = obj["cited_evidence_ids"]
        require(type(cited) is list and len(cited) == len(set(cited)) and set(cited) <= self.sources.keys())
        claims = obj["claims"]
        require(type(claims) is list and 1 <= len(claims) <= 24)
        used, spans = set(), []
        for claim in claims:
            exact(claim, "kind", "span", "evidence_id", "source_quote")
            span = string(claim["span"])
            spans.append(span)
            kind, key, quote = claim["kind"], claim["evidence_id"], claim["source_quote"]
            if kind in ("feeling", "opinion", "wish", "question"):
                require(key is None and quote == "")
                continue
            source = self.sources[key]
            require(string(quote) in source.text)
            used.add(key)
            if kind == "fact":
                require(source.role in ("owner", "user", "memory"))
            elif kind == "profile":
                require(source.role == "profile")
            elif kind in ("said", "complete_previous"):
                require(source.role == "assistant" and quote in span)
                if kind == "complete_previous":
                    require(key == self.complete and quote == source.text)
            else:
                raise ValueError("unknown_kind")
        require(used == set(cited) and "".join(spans) == text)
        return text
