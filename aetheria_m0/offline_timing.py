"""Isolated mock measurement. No chat contents or request identifiers."""
import os
import time

ENABLED = os.environ.get("QG_TIMING") == "1"


def mark(layer, method):
    if ENABLED and method in ("submit", "cancel", "conversation_status", "get", "workshop_state", "workshop_validate", "workshop_receipt", "outfit_frame", "outfit_begin",
                               "outfit_open", "outfit_watch", "outfit_retire", "workshop_retire",
                               "database_closed"):
        os.write(2, f"{time.monotonic_ns()} {layer} {method}\n".encode())
