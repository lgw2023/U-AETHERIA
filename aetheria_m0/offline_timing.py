"""Isolated mock measurement. No chat contents or request identifiers."""
import os
import time

ENABLED = os.environ.get("QG_TIMING") == "1"


def mark(layer, method):
    if ENABLED and method in ("submit", "cancel", "conversation_status", "get", "presentation_state", "presentation_validate"):
        os.write(2, f"{time.monotonic_ns()} {layer} {method}\n".encode())
