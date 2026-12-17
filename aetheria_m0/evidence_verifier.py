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


ROLE_SCHEMA = "semantic_roles_v1"
EXTERNAL_IDS = frozenset(f"p{i}" for i in range(1, 17))


def subject_reference(value, quote, bindings, source_id):
    """Request-local aliases never establish persistent identity."""
    if value in ("owner", "character"):
        return value
    exact(value, "external_id", "mention")
    key, mention = string(value["external_id"]), string(value["mention"])
    require(key in EXTERNAL_IDS and len(mention) <= 80)
    require(quote.find(mention) >= 0 and quote.find(mention) == quote.rfind(mention))
    binding = (source_id, mention)
    require(bindings.setdefault(key, binding) == binding)
    require(sum(known == binding for known in bindings.values()) == 1)
    return key


def evidence(current, archive):
    # Numbering is shared with the wire prompt. IDs have no meaning outside
    # this witness. Core separately checks every dependency at settlement.
    marker = archive["grounding"]
    if marker["schema"] in ("grounded_reply_v2", "grounded_reply_v3"):
        if "role_schema" in marker:
            exact(marker, "schema", "nonce", "delivery", "public_chars", "role_schema")
            require(marker["schema"] == "grounded_reply_v3" and marker["role_schema"] == ROLE_SCHEMA)
        else:
            exact(marker, "schema", "nonce", "delivery", "public_chars")
        require(type(marker["public_chars"]) is int and 0 <= marker["public_chars"] <= 8000)
    else:
        exact(marker, "schema", "nonce", "delivery")
        require(marker["schema"] == "grounded_reply_v1")
    require(marker["delivery"] in (None, "original", "shortened"))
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

    schema = "grounded_reply_v1"

    def project(self, raw):
        try:
            text = self.verify(record(raw, self.schema))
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


class CompactReview(GroundedReview):
    """Each ordered part owns one contiguous interval of speech, exactly once."""
    schema = "grounded_reply_v2"

    def __init__(self, current, archive):
        super().__init__(current, archive)
        marker = archive["grounding"]
        self.limit = marker["public_chars"]
        self.shortened = None
        if marker["delivery"] == "shortened" and archive["turns"]:
            entries = archive["turns"][-1]["entries"]
            if [e["role"] for e in entries] == ["user", "assistant"]:
                self.shortened = list(self.sources)[sum(len(t["entries"]) for t in archive["turns"])]

    def verify(self, obj):
        exact(obj, "schema", "parts")
        parts = obj["parts"]
        require(type(parts) is list and 1 <= len(parts) <= 24)
        claims, used = [], set()
        for part in parts:
            require(type(part) is list and len(part) in (2, 4, 5))
            kind, span = part[:2]
            key, quote = None, ""
            if kind in ("feeling", "opinion", "wish", "question", "hypothesis"):
                require(len(part) == 2)
                if kind == "hypothesis":
                    kind = "opinion"
            else:
                require(len(part) == (5 if kind == "fact" else 4))
                key, quote = part[2:4]
                source = self.sources[key]
                used.add(key)
                if kind == "fact":
                    # These are model-supplied source anchors, never a local
                    # guess about the meaning of a word or grammatical role.
                    relation = part[4]
                    require(type(relation) is list and len(relation) == 6)
                    require(relation[-1] in ("asserted", "denied", "planned", "reported",
                                             "conditional", "uncertain", "corrected", "asked"))
                    require(any(x is not None for x in relation[:5]))
                    for anchor in relation[:5]:
                        require(anchor is None or string(anchor) in quote)
                elif kind == "shortened_previous":
                    require(key == self.shortened and quote == source.text)
                    kind = "said"
                else:
                    require(kind in ("said", "complete_previous", "profile"))
            claims.append(dict(kind=kind, span=span, evidence_id=key, source_quote=quote))
        reply = "".join(string(c["span"]) for c in claims)
        require(not self.limit or len(reply) <= self.limit)
        # Share the exact scope, receipt, source role, quote and nested-frame
        # checks with V1. Never publish a subset when a later part fails.
        return super().verify(dict(schema=self.schema, reply=reply, speech_act="answer",
                                   uncertainty_flag=False, claims=claims, cited_evidence_ids=list(used)))


class NamedReview(CompactReview):
    """One public span may depend on multiple, independently scoped premises."""
    schema = "grounded_reply_v3"
    primary = {"actor", "action", "object", "recipient", "time"}
    anchors = primary | {"condition", "quantity", "negation"}

    def __init__(self, current, archive):
        super().__init__(current, archive)
        self.semantic_roles = archive["grounding"].get("role_schema") == ROLE_SCHEMA

    def premise(self, item, bindings):
        exact(item, "evidence_id", "quote", "relation")
        source = self.sources[item["evidence_id"]]
        quote = string(item["quote"])
        require(source.role in ("owner", "user", "memory") and quote in source.text)
        rel = item["relation"]
        require(type(rel) is dict and rel.get("mode") in (
            "asserted", "denied", "planned", "reported", "conditional", "uncertain", "corrected", "asked"))
        keys = rel.keys() - {"mode"}
        require(keys <= self.anchors and keys & self.primary)
        if not self.semantic_roles:
            # Legacy witnesses must reproduce their original decision on recovery.
            require(all(string(rel[k]) in quote for k in keys))
            return
        for key in keys:
            if key in ("actor", "recipient"):
                subject_reference(rel[key], quote, bindings, item["evidence_id"])
            else:
                require(len(string(rel[key])) <= 512)

    def verify(self, obj):
        exact(obj, "schema", "parts")
        parts = obj["parts"]
        require(type(parts) is list and 1 <= len(parts) <= 24)
        spans, count, bindings = [], 0, {}
        for part in parts:
            kind, text = part["kind"], string(part["text"])
            spans.append(text)
            if kind in ("profile", "said", "complete_previous", "shortened_previous"):
                exact(part, "kind", "text", "evidence_id", "quote")
                key, quote = part["evidence_id"], string(part["quote"])
                source = self.sources[key]
                require(source.role == ("profile" if kind == "profile" else "assistant"))
                require(quote in source.text and quote in text)
                if kind in ("complete_previous", "shortened_previous"):
                    receipt = self.complete if kind == "complete_previous" else self.shortened
                    require(key == receipt and quote == source.text)
                continue
            require(kind in ("fact", "feeling", "opinion", "wish", "question", "hypothesis"))
            if kind == "fact" or "basis" in part:
                exact(part, "kind", "text", "basis")
                basis = part["basis"]
                require(type(basis) is list and 1 <= len(basis) <= 4)
                count += len(basis)
                require(count <= 24)
                for item in basis:
                    self.premise(item, bindings)
            else:
                exact(part, "kind", "text")
        reply = "".join(spans)
        require(not self.limit or len(reply) <= self.limit)
        require(not any(key in reply for key in self.sources))
        for span in (*spans, reply):
            try:
                nested = json.loads(span)
            except ValueError:
                continue
            require(not isinstance(nested, (dict, list)))
        return reply
