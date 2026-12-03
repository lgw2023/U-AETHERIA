"""Recompute Spike C statistics from logged per-call milliseconds."""

import hashlib
import json
import re
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from statistics import median


def recount(folder):
    manifest = json.loads((folder / "verification.json").read_text())
    for name in ("wire-first.log", "wire-fixed.log", "wire-final.log"):
        log = (folder / name).read_bytes()
        checksum = hashlib.sha256(log).hexdigest()
        if name in manifest["artifacts"]:
            assert checksum == manifest["artifacts"][name]
        (raw,) = re.findall(
            r"fresh TLS \+ status ms n=30 .*? raw (\[[^\n]+\])", log.decode()
        )
        values = sorted(json.loads(raw, parse_float=Decimal))
        assert len(values) == 30
        m, p = median(values), values[28]
        print(
            name,
            len(values),
            "median",
            m,
            "P95",
            p,
            "display",
            m.quantize(Decimal(".001"), rounding=ROUND_HALF_UP),
            p,
            "sha256",
            checksum,
        )


if __name__ == "__main__":
    recount(Path(sys.argv[1]))
