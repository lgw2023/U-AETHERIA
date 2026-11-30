"""IOS-04 private Simulator bridge; never a production pairing or API server."""

from .bridge import BridgeError, CoreBridge

__all__ = ["BridgeError", "CoreBridge"]
