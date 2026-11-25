"""Export private native AppKit pose evidence from the audited DeepSeek pack."""

import argparse
from functools import partial
import json
import os
from pathlib import Path
import plistlib
import tempfile
import time
from unittest.mock import patch

from workshop_acceptance import EXPRESSIONS, provenance, session
from pet_window import Catalog, build, owned_host, parser
from portraits import read_portrait
from workshop import read_workshop


def capture(pack, output):
    os.umask(0o077)
    output.mkdir(mode=0o700)
    meta = provenance()
    clips, _ = read_workshop("DeepSeek", root=pack)
    assert len(clips["clips"]) == 7 and tuple(clips["expressions"]) == EXPRESSIONS
    with tempfile.TemporaryDirectory(prefix="a2-visual-", dir="/tmp") as temp:
        root = Path(temp)
        args = parser().parse_args(["--state", temp, "--start-host", "mock", "--core-state", str(root / "core")])
        args.probe = True
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True}))
        binary = build(args, root / "build")
        with (owned_host(args), patch("run.read_portrait", partial(read_portrait, root=pack)),
              patch("run.read_workshop", partial(read_workshop, root=pack)),
              patch.dict(os.environ, AETHERIA_WORKSHOP_CAPTURE=str(output.resolve())),
              session(args, binary, Catalog(root / "assets"), output / "manual.jsonl") as pet):
            window = pet.window()
            assert window["native_portrait"] and (window["width"], window["height"]) == (186, 248)
            pet.select("待机", False)
            for clip in clips["clips"]:
                pet.select(clip["name"], clip["ms"][0] > 0)
                time.sleep(sum(clip["ms"]) / 1000 + .3)
            for expression in EXPRESSIONS:
                pet.select(expression, False)
            snapshot = pet.trace()
            assert not snapshot["dropped"]
            for event in snapshot["events"]:
                assert (output / event["capture"]).is_file()
            for clip in clips["clips"]:
                frames = [e for e in snapshot["events"] if e["selection"] == clip["name"] and e["event"] == "frame"]
                assert [e["frame"] for e in frames] == list(range(len(clip["frames"])))
            (output / "poses.json").write_text(json.dumps({**meta, "window": window, "trace": snapshot}, ensure_ascii=False))
            pet.quit()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--pack", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    args = cli.parse_args()
    capture(args.pack, args.output)
