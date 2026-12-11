"""Entry point of the signed, standalone macOS recovery bundle."""
import json
from pathlib import Path
import sys

entry = Path(__file__).resolve()
runtime = entry.parents[3]
sys.path[:0] = [str(runtime), str(entry.parent)]

from dependencies import LOCK_RESOURCE, inspect
from aetheria_m0.offline_recovery import main

resources = runtime.parent
build = json.loads((resources / "build.json").read_bytes())
dependencies = build["dependencies"]
paths = [Path(dependencies[k]["path"]) for k in ("python", "node", "dsh")]
if inspect(*paths, dependencies["dsh"]["required"], resources / LOCK_RESOURCE) != dependencies:
    raise SystemExit("Recovery runtime identity changed")
main(*paths[1:])
