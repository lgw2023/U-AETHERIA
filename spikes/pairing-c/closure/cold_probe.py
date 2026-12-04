"""Fresh process probe; raw synthetic credentials travel only over stdin."""

import json
import subprocess
import sys
from pathlib import Path

from c3.anchored import AnchoredAuthority, EpochItem
from authority import DENIED, Quarantined, uid
from recovery import Admission, Recovery

out = Path(sys.argv[1])
item = EpochItem(out / "anchor-item", out / "c3-anchor.keychain-db", sys.argv[2])
gate = Recovery(
    out / "recovery", lambda: subprocess.check_output([out / "attest-caller"]), item
)
cert, tokens = json.load(sys.stdin)
admission = Admission(gate, AnchoredAuthority)
point = sys.argv[3] if len(sys.argv) == 4 else "switched"
if point == "switched":
    auth = admission.require()
    with auth.tx() as db:
        for table in (
            "pairing",
            "session",
            "challenge",
            "installation_binding",
            "approval",
            "outcome",
        ):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
else:
    assert (
        admission.authority is None and admission.reason == "operator recovery required"
    )
assert admission.rpc("check", {"access": tokens["access"]}, cert) == DENIED
assert (
    admission.rpc("refresh", {"refresh": tokens["refresh"], "operation": uid()}, cert)
    == DENIED
)
print(
    "cold interpreter",
    point,
    "access and refresh denied",
    admission.reason or "empty ledger",
)
