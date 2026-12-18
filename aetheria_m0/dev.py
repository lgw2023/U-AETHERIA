"""Development CLI. Apply defaults before importing any protocol constants."""
import os
import runpy


def configure():
    for name in ("UNIFIED_GATEWAY", "SCHEMA_PIPELINE", "SCHEMA_V2"):
        os.environ.setdefault("AETHERIA_" + name, "1")
    for name in ("EMOTION_PROJECTION", "PROACTIVE_HINTS"):
        os.environ.setdefault("AETHERIA_" + name, "0")


if __name__ == "__main__":
    configure()
    runpy.run_module("aetheria_m0", run_name="__main__")
