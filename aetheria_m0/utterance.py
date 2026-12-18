"""Untrusted text-worker records. A field boundary is never an evidence grant."""
from dataclasses import dataclass
import json


def fields(raw, keys, limit=2048):
    """Reject duplicate keys, arrays masquerading as objects and non-text leaves."""
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError
        return obj

    if not raw.lstrip().startswith('{') or len(raw) > limit:
        return None
    try:
        obj = json.loads(raw, object_pairs_hook=unique)
        if (type(obj) is not dict or obj.keys() != keys or
                any(type(v) is not str or '\x00' in v for v in obj.values())):
            return None
        for value in obj.values():
            value.encode('utf-8', 'strict')
        return obj
    except (ValueError, RecursionError):
        return None


@dataclass(frozen=True)
class Projection:
    text: str
    # Only compare authored speech. A smaller wire representation proves nothing.
    spoken: str | None = None

    @property
    def shortened(self):
        return bool(self.spoken and len(self.text) < len(self.spoken))

    @property
    def intact(self):
        return bool(self.spoken and self.spoken == self.text)
