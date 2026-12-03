"""Fixture client. Transport failures and authenticated terminal refusals have different effects."""

import ssl
from gateway import call
from authority import DENIED


def reconnect(endpoint, dns, root, vault):
    # Storage access is the first boundary. Do not interpret a locked key as a new install.
    try:
        identity, access = vault.load()
    except FileNotFoundError:
        return "pair-again"
    except PermissionError:
        return "unlock"
    try:
        result = call(endpoint, dns, root, "check", {"access": access}, identity)
    except FileNotFoundError:
        return "pair-again"
    except PermissionError:
        return "unlock"
    except ssl.SSLError:
        return "identity-error"
    except OSError:
        return "offline"
    if result == DENIED:
        # An expired access also gets this generic result. The spike conservatively
        # disconnects. Explicit refresh before expiry is a separate client operation.
        vault.clear()
        return "pair-again"
    return "connected" if result == {"result": "pairing.status"} else "unavailable"
