"""Fresh process probe; raw synthetic credentials travel only over stdin."""
import json
import subprocess
import sys
from pathlib import Path

from c3.anchored import AnchoredAuthority, EpochItem
from authority import DENIED, uid
from recovery import Recovery

out = Path(sys.argv[1])
item = EpochItem(out / "anchor-item", out / "c3-anchor.keychain-db", sys.argv[2])
gate = Recovery(out / "recovery", lambda: subprocess.check_output([out / "attest-caller"]), item)
auth = gate.open_service(AnchoredAuthority)
cert, tokens = json.load(sys.stdin)
assert auth.rpc("check", {"access": tokens["access"]}, cert) == DENIED
assert auth.rpc("refresh", {"refresh": tokens["refresh"], "operation": uid()}, cert) == DENIED
print("cold interpreter: both previously active credentials denied")
