"""Inject revocation at four boundaries of a local, one-shot synthetic PNG."""

from hashlib import sha256
import json

from transport_probe import Broker

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000200000002080600000072b60d24"
    "0000001149444154789c636060f8ff9f0104610c0041d007f9bbacb6d1"
    "0000000049454e44ae426082"
)
PHASES = ("before_transfer", "in_transfer", "after_processing", "before_writeback")


def process_fixture(receiver, still_authorized):
    """A local adapter that consumes the fixture in memory and returns only metadata."""
    if not still_authorized() or receiver != PNG:
        return None
    return {"sha256": sha256(receiver).hexdigest()}


def trial(revoke_at):
    broker = Broker()
    issued_scope = ("synthetic-owner", 1, 1)
    current_scope = issued_scope
    source = bytearray(PNG)
    handle = broker.issue(issued_scope, source)
    receiver = None
    processed = None
    delivered = None
    events = []

    def boundary(phase):
        nonlocal current_scope
        events.append(phase)
        if phase == revoke_at:
            current_scope = ("synthetic-owner", 2, 2)
            broker.clear()
        return current_scope == issued_scope

    try:
        if boundary("before_transfer"):
            borrowed = broker.redeem(handle, current_scope)
            assert borrowed is source
            receiver = bytearray(borrowed)
            if boundary("in_transfer"):
                processed = process_fixture(receiver, lambda: current_scope == issued_scope)
                if boundary("after_processing") and boundary("before_writeback"):
                    delivered = processed
    finally:
        broker.clear()
        source[:] = bytes(len(source))
        if receiver is not None:
            receiver[:] = bytes(len(receiver))

    return {
        "revoke_at": revoke_at,
        "events": events,
        "transferred": receiver is not None,
        "processed": processed is not None,
        "delivered": delivered,
        "cleanup": {
            "source_zeroed": not any(source),
            "receiver_zeroed": None if receiver is None else not any(receiver),
            "old_handle_rejected": broker.redeem(handle, issued_scope) is None,
            "outstanding_handles": len(broker.resources),
        },
    }


def probe():
    expected = {
        "before_transfer": (False, False),
        "in_transfer": (True, False),
        "after_processing": (True, True),
        "before_writeback": (True, True),
    }
    rows = [trial(phase) for phase in (*PHASES, None)]
    for row in rows:
        phase = row["revoke_at"]
        assert row["cleanup"]["source_zeroed"]
        assert row["cleanup"]["receiver_zeroed"] is (True if row["transferred"] else None)
        assert row["cleanup"]["old_handle_rejected"]
        assert row["cleanup"]["outstanding_handles"] == 0
        if phase is None:
            assert row["delivered"] == {"sha256": sha256(PNG).hexdigest()}
        else:
            assert row["events"][-1] == phase
            assert (row["transferred"], row["processed"]) == expected[phase]
            assert row["delivered"] is None
    return {"fixture_bytes": len(PNG), "fixture_sha256": sha256(PNG).hexdigest(), "trials": rows}


if __name__ == "__main__":
    print(json.dumps(probe(), indent=2, sort_keys=True))
