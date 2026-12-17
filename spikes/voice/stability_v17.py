#!/usr/bin/env python3
"""V17 PCM-output resident acceptance wrapper over stability_v16.

Reuses the exact V16/V17 real-monotonic host/worker acceptance loop and adds
the opt-in V17 actual-rendered PCM stream by default. No separate loop or
audio path is implemented here. Short runs are development checks only; the
1800 s run must be executed independently at 1:1 real monotonic time.
"""

from __future__ import annotations

import sys
from typing import Dict, Optional, Sequence

from stability_v16 import (
    V17_STABILITY_SCHEMA,
    main as _v16_main,
    run_v16_stability,
)


def run_v17_stability(**kwargs: object) -> Dict[str, object]:
    kwargs.setdefault("pcm_output", True)
    report = run_v16_stability(**kwargs)  # type: ignore[arg-type]
    if report.get("schema") != V17_STABILITY_SCHEMA:
        raise RuntimeError("v17_stability_schema_mismatch")
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--pcm-output" not in args:
        args.append("--pcm-output")
    return _v16_main(args)


if __name__ == "__main__":
    sys.exit(main())
