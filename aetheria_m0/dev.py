"""Development CLI. Apply defaults before importing any protocol constants."""
import os
import runpy
import sys


def configure():
    from aetheria_m0.entry import configure as product
    product()
    # Enables review of an open-ended grant, never grants permission on startup.
    os.environ.setdefault("AETHERIA_DEV_CONTINUOUS", "1")


if __name__ == "__main__":
    configure()
    if any(arg.split("=", 1)[0] in ("--metal-preview", "-h", "--help") for arg in sys.argv[1:]):
        from .__main__ import cli
        cli(development=True)
    else:
        runpy.run_module("aetheria_m0", run_name="__main__")
