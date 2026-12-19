"""Development CLI. Apply defaults before importing any protocol constants."""
import os
import runpy
import sys


def configure():
    for name in ("UNIFIED_GATEWAY", "SCHEMA_PIPELINE", "SCHEMA_V2"):
        os.environ.setdefault("AETHERIA_" + name, "1")
    os.environ.setdefault("AETHERIA_EMOTION_PROJECTION", "1")
    os.environ.setdefault("AETHERIA_PROACTIVE_HINTS", "1")
    # Enables review of an open-ended grant, never grants permission on startup.
    os.environ.setdefault("AETHERIA_DEV_CONTINUOUS", "1")


if __name__ == "__main__":
    configure()
    if any(arg.split("=", 1)[0] in ("--metal-preview", "-h", "--help") for arg in sys.argv[1:]):
        from .__main__ import cli
        cli(development=True)
    else:
        runpy.run_module("aetheria_m0", run_name="__main__")
