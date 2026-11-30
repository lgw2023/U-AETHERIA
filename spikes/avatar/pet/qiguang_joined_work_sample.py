#!/usr/bin/env python3
"""Prepare or verify the private fourteen-source work close-to-empty-hands sample."""

from hashlib import sha256
import json
from pathlib import Path

if __package__:
    from . import qiguang_work_sample as work
else:
    import qiguang_work_sample as work

SCHEMA = "qiguang-work-close-putdown-sample/v1"
CLIP = "work-close-putdown"
POSES = ("WP01", "WP04", "WP05", "WP03", "WP06", "WP07", "WP08", "WP09",
         "WP10", "WP11", "WP12", "WP13", "WP14", "W01")
DURATIONS = (240, 240, 180, 540, 180, 180, 180, 120, 120, 120, 120, 120, 120, 360)
PHASES = ("enter", "close", "turn-grip", "closed", "lower-hands", "open-hand", "last-touch",
          "lower", "lower", "lower", "boundary-out", "boundary-out", "boundary-out", "idle-return")
CONTROL_POLICY = {**work.CONTROL_POLICY, "entry": "work/W01", "stop": "work/W01",
                  "complete": "work/W01", "reduced": "work/W01"}
PUTDOWN = work.INDEX.with_name("qiguang-work-book-putdown-sources.json")
ACCEPTANCE = work.REPOSITORY / "docs/quality/qiguang-work-close-putdown-r01-2026-11-29.json"


def _recipe():
    accepted = json.loads(work._regular_bytes(ACCEPTANCE))
    indexes = {p.relative_to(work.REPOSITORY).as_posix(): sha256(work._regular_bytes(p)).hexdigest()
               for p in (work.INDEX, PUTDOWN)}
    work.require(indexes == accepted["sourceIndexes"], "source indexes differ from the accepted joined review")
    closing, _ = work._load_review_index()
    assets = {a["id"]: {k: a[k] for k in ("id", "filename", "bytes", "sha256")} for a in closing["assets"]}
    putdown = json.loads(work._regular_bytes(PUTDOWN))
    work.require(tuple(a["id"] for a in putdown["sources"]) == POSES[3:], "unexpected putdown source order")
    for item in putdown["sources"]:
        aid = "work." + item["id"]
        source = dict(id=aid, filename=item["basename"], bytes=item["bytes"], sha256=item["sha256"])
        work.require(Path(source["filename"]).name == source["filename"], "registered filename must be a basename")
        work.require(assets.setdefault(aid, source) == source, "shared WP03 identity differs")
    sequence, digest = work.export_sequence(CLIP, POSES, PHASES, DURATIONS, "W01", "W01")
    routes = {"work/" + p: "work." + p for p in POSES}
    work.require(set(assets) == set(routes.values()) and len({a["sha256"] for a in assets.values()}) == 14,
                 "expected fourteen distinct originals")
    index = {"assets": list(assets.values()), "groups": [{"id": CLIP, "assets": list(routes.values())}]}
    provenance = {"source_indexes": indexes, "semantic_routes": routes,
        "timing_source": {"path": work.TIMING_SOURCE.relative_to(work.REPOSITORY).as_posix(),
                          "export": "getScript('work-close-putdown')", "sha256": digest},
        "art_visual_review_performed": False, "original_files_modified": False}
    return index, sequence, routes, provenance


def prepare_sample(output, asset_roots=(), *, synthetic=False):
    return work.prepare_sample(output, asset_roots, synthetic=synthetic, recipe=_recipe,
                               schema=SCHEMA, policy=CONTROL_POLICY)


def verify_sample(path, *, checkpoint=None):
    return work.verify_sample(path, checkpoint=checkpoint, recipe=_recipe, schema=SCHEMA, policy=CONTROL_POLICY)


if __name__ == "__main__":
    raise SystemExit(work.main(prepare_fn=prepare_sample, verify_fn=verify_sample, schema=SCHEMA, description=__doc__))
