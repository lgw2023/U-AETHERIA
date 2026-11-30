#!/usr/bin/env python3
"""Prepare/verify the private four-pose work-closing native sample.

Original inputs use the accepted review index and direct registered basenames.
The new repository-external output contains four byte-identical originals, or
four explicitly selected geometric fixtures. This is a local sample contract.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

if __package__:
    from . import qiguang_sample as _support
else:
    import qiguang_sample as _support


REPOSITORY = Path(__file__).resolve().parents[3]
INDEX = REPOSITORY / "docs/art-direction/qiguang-work-closing-review-index.json"
SOURCE_RECORD = "docs/quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.json"
TIMING_SOURCE = REPOSITORY / "spikes/avatar/art-preview/pose-preview-core.js"
SCHEMA = "qiguang-work-closing-sample/v1"
POSES = ("WP01", "WP04", "WP05", "WP03")
ORIGINAL_SIZE = (1086, 1448)
SYNTHETIC_SIZE = (186, 248)
CONTROL_POLICY = {
    "entry": "work/WP01", "stop": "work/WP01", "complete": "work/WP03",
    "reduced": "work/WP03", "hidden": "cancel-and-keep-current", "pause_resume": False,
}
SYNTHETIC_RECEIPT = {"status": "synthetic", "original_files_read": 0,
                     "generator": "rgba-geometric-v1"}
SOURCE_CHECKS = {"status": "passed", "source_records": 1, "field_bindings": 13,
                 "semantic_assets": 4, "unique_sha256": 4, "errors": []}
SampleError = _support.SampleError
require = _support.require
png_info = _support.png_info
_regular_bytes = _support._regular_bytes
_synthetic_png = _support._synthetic_png
_write_new = _support._write_new


def _same_json(actual, expected):
    # JSON booleans, integer counters and numeric durations have distinct types.
    return json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)


def _load_review_index():
    try:
        index, checks = _support._review_module().load_index(INDEX)
        require(_same_json(checks, SOURCE_CHECKS), "review index source bindings failed")
        require(index["sources"] == {"work-closing": {
            "path": SOURCE_RECORD, "acceptance_report": SOURCE_RECORD.removesuffix(".json") + ".md"}},
            "work-closing review source changed")
        by_id = {a["id"]: a for a in index["assets"]}
        require(set(by_id) == {"work." + p for p in POSES}, "expected exactly four work review assets")
        for position, pose in enumerate(POSES):
            asset = by_id["work." + pose]
            require("aliases" not in asset and "equivalent_to" not in asset
                    and asset["provenance"] == {"source": "work-closing", "fields": {
                        "filename": f"/sources/{position}/file", "bytes": f"/sources/{position}/bytes",
                        "sha256": f"/sources/{position}/sha256"}}, "work review asset binding changed")
        require(len(index["groups"]) == 1, "expected one work-closing review group")
        group = index["groups"][0]
        require(group["id"] == "work-closing" and group["assets"] == ["work." + p for p in POSES]
                and not group.get("optional_assets") and group["membership_source"] == {
                    "source": "work-closing", "pointer": "/player/poses"}, "work review membership changed")
        return index, checks
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, SampleError):
            raise
        raise SampleError("review index or recorded source fields are invalid") from exc


def load_sequence():
    return export_sequence("work-close", POSES, ("enter", "close", "turn-grip", "closed"),
                           (240, 240, 180, 540), "WP01", "WP03")


def export_sequence(clip, poses, phases, durations, reset, final):
    """Export the accepted timing from the shared player, including endpoints."""
    try:
        before = sha256(TIMING_SOURCE.read_bytes()).hexdigest()
        result = subprocess.run(
            ["node", "-e", "process.stdout.write(JSON.stringify(require(process.argv[1]).getScript(process.argv[2])))",
             str(TIMING_SOURCE), clip], check=True, capture_output=True, text=True, timeout=15)
        source = json.loads(result.stdout)
        require(sha256(TIMING_SOURCE.read_bytes()).hexdigest() == before, "timing source changed during export")
        steps = source["segments"]
        accepted = [dict(pose=p, phase=f, durationMs=d) for p, f, d in zip(
            poses, phases, durations)]
        require(_same_json(steps, accepted) and type(source["totalMs"]) is int
                and source["totalMs"] == sum(s["durationMs"] for s in steps) == sum(durations),
                f"{clip} must retain its accepted segment timing")
        require(source["resetPose"] == reset and source["fallback"] == source["finalPose"] == final,
                "work-close control endpoints changed")
        return {"id": clip, "total_ms": source["totalMs"], "segments": [
            {"pose": s["pose"], "route": "work/" + s["pose"], "phase": s["phase"],
             "duration_ms": s["durationMs"]} for s in steps]}, before
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, SampleError):
            raise
        raise SampleError("Node could not export the checked work-close timing definition") from exc


def _recipe():
    before = sha256(_regular_bytes(INDEX, limit=1024 * 1024)).hexdigest()
    index, checks = _load_review_index()
    require(sha256(_regular_bytes(INDEX, limit=1024 * 1024)).hexdigest() == before,
            "review index changed during verification")
    sequence, timing_sha = load_sequence()
    routes = {"work/" + p: "work." + p for p in POSES}
    provenance = {
        "review_index": {"path": INDEX.relative_to(REPOSITORY).as_posix(), "sha256": before,
                         "source_checks": checks},
        "timing_source": {"path": TIMING_SOURCE.relative_to(REPOSITORY).as_posix(),
                          "sha256": timing_sha, "export": "getScript('work-close')"},
        "semantic_routes": routes,
        "art_visual_review_performed": False, "original_files_modified": False,
    }
    return index, sequence, routes, provenance


def _original_inputs(index, routes, roots):
    # Bound each registered file before the generic intake helper opens it.
    # No directory traversal or unregistered package member is needed here.
    for root in roots:
        for asset in index["assets"]:
            candidate = root / asset["filename"]
            if candidate.exists() or candidate.is_symlink():
                _regular_bytes(candidate)
    receipt = _support._review_module().inspect_assets(index, roots, [index["groups"][0]["id"]])
    _verify_intake(receipt, index, routes)
    inputs = {}
    for record in receipt["results"]:
        match = record["matches"][0]
        data = _regular_bytes(roots[match["root"] - 1] / match["filename"])
        require(len(data) == record["expected"]["bytes"]
                and sha256(data).hexdigest() == record["expected"]["sha256"],
                "original changed after input verification")
        inputs[record["id"]] = data
    return inputs, receipt


def _source_commit():
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPOSITORY,
                                         text=True, stderr=subprocess.PIPE, timeout=5).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise SampleError("source commit could not be identified") from exc
    require(re.fullmatch(r"[0-9a-f]{40}", commit), "invalid source commit")
    return commit


def prepare_sample(output, asset_roots=(), *, synthetic=False, recipe=_recipe, schema=SCHEMA, policy=CONTROL_POLICY):
    """Create sample.json in a new external directory; leave no failed output."""
    require(type(synthetic) is bool and bool(synthetic) != bool(asset_roots),
            "choose exactly one of explicit asset roots or synthetic inputs")
    roots = _support._input_roots(asset_roots)
    destination = _support._output_path(output, roots)
    require(destination.parent.is_dir(), "output parent must be an existing directory")
    index, sequence, routes, provenance = recipe()
    if synthetic:
        inputs = {aid: _synthetic_png(*SYNTHETIC_SIZE, seed) for seed, aid in enumerate(routes.values())}
        provenance["input_verification"] = dict(SYNTHETIC_RECEIPT)
    else:
        inputs, provenance["input_verification"] = _original_inputs(index, routes, roots)
    size = SYNTHETIC_SIZE if synthetic else ORIGINAL_SIZE
    assets, images = {}, {}
    for route, aid in routes.items():
        data = inputs[aid]
        digest = sha256(data).hexdigest()
        require(png_info(data) == size, "PNG dimensions differ from the selected input kind")
        require(digest not in images, "work sample must contain four distinct PNGs" if schema == SCHEMA else "joined sample requires fourteen distinct PNGs")
        images[digest] = data
        assets[route] = {"path": f"images/{digest}.png", "sha256": digest, "bytes": len(data),
                         "width": size[0], "height": size[1]}
    manifest = {"schema": schema, "input_kind": "synthetic" if synthetic else "original",
                "source_commit": _source_commit(), "assets": assets, "sequence": sequence,
                "control_policy": dict(policy), "provenance": provenance}
    created = False
    try:
        destination.mkdir(mode=0o700, exist_ok=False)
        created = True
        (destination / "images").mkdir(mode=0o700)
        for digest, data in images.items():
            _write_new(destination / "images" / (digest + ".png"), data)
        path = destination / "sample.json"
        _write_new(path, (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode())
        verify_sample(path, recipe=recipe, schema=schema, policy=policy)
        return path
    except (OSError, ValueError) as exc:
        if created:
            shutil.rmtree(destination)
        if isinstance(exc, SampleError):
            raise
        raise SampleError("the new private sample directory could not be created") from exc


def prepare_synthetic(output):
    return prepare_sample(output, synthetic=True)


def _verify_intake(receipt, index, routes):
    require(isinstance(receipt, dict) and set(receipt) == {
        "status", "selected_groups", "semantic_assets", "required_semantic_assets", "unique_sha256",
        "roots_supplied", "files_checked", "files_read", "counts", "required_missing", "results"},
        "original sample requires a complete successful intake receipt")
    fixed = {"status": "verified", "selected_groups": [index["groups"][0]["id"]], "semantic_assets": len(routes),
             "required_semantic_assets": len(routes), "unique_sha256": len(routes), "required_missing": 0,
             "counts": {"verified": len(routes), "missing": 0, "mismatch": 0, "conflict": 0}}
    require(all(_same_json(receipt.get(k), v) for k, v in fixed.items()),
            "required originals are missing, unreadable, conflicting, or differ from approved hashes")
    records, root_count = receipt["results"], receipt["roots_supplied"]
    require(isinstance(records, list) and len(records) == len(routes) and type(root_count) is int and root_count > 0,
            "invalid original intake inventory")
    by_id = {a["id"]: a for a in index["assets"]}
    seen, read_files = set(), set()
    for record in records:
        require(isinstance(record, dict) and set(record) == {"id", "required", "status", "expected", "matches"}
                and isinstance(record.get("id"), str) and record["id"] in routes.values(),
                "unregistered intake semantic asset")
        aid = record["id"]
        require(aid not in seen and record["required"] is True and record["status"] == "verified",
                "duplicate or unverified intake asset")
        seen.add(aid)
        expected = {k: by_id[aid][k] for k in ("bytes", "sha256")}
        require(_same_json(record["expected"], expected), "intake identity differs from review index")
        require(isinstance(record["matches"], list) and record["matches"], "intake asset has no verified file")
        for match in record["matches"]:
            require(isinstance(match, dict) and set(match) == {"root", "filename", "status", "bytes", "sha256"}
                    and type(match["root"]) is int and 1 <= match["root"] <= root_count
                    and match["filename"] == by_id[aid]["filename"] and match["status"] == "read"
                    and type(match["bytes"]) is int
                    and all(match[k] == v for k, v in expected.items()), "invalid intake file identity")
            key = (match["root"], match["filename"])
            require(key not in read_files, "duplicate intake file")
            read_files.add(key)
    require(seen == set(routes.values())
            and all(type(receipt[k]) is int and receipt[k] == len(read_files)
                    for k in ("files_read", "files_checked")), "intake file counts do not match its records")


def verify_sample(sample_path, *, checkpoint=None, recipe=_recipe, schema=SCHEMA, policy=CONTROL_POLICY):
    """Check the closed inventory, source identities, PNG data and shared recipe."""
    path = Path(sample_path).expanduser()
    require(path.name == "sample.json" and not path.parent.is_symlink(),
            "sample.json must be in a direct sample directory")
    root = path.parent.resolve()
    require(not root.is_relative_to(REPOSITORY), "sample must be outside the repository")
    try:
        manifest = json.loads(_regular_bytes(path, limit=1024 * 1024), object_pairs_hook=_support._json_object)
        require(isinstance(manifest, dict) and set(manifest) == {
            "schema", "input_kind", "source_commit", "assets", "sequence", "control_policy", "provenance"}
            and manifest["schema"] == schema, "unknown or malformed sample schema")
        kind = manifest["input_kind"]
        require(kind in ("original", "synthetic"), "sample must declare original or synthetic inputs")
        require(isinstance(manifest["source_commit"], str)
                and re.fullmatch(r"[0-9a-f]{40}", manifest["source_commit"]), "invalid source commit")
        index, sequence, routes, provenance = recipe()
        require(_same_json(manifest["sequence"], sequence), "sample timing differs from shared work-close definition")
        require(_same_json(manifest["control_policy"], policy), "work-closing control policy differs")
        actual = manifest["provenance"]
        require(isinstance(actual, dict) and set(actual) == set(provenance) | {"input_verification"}
                and all(_same_json(actual[k], v) for k, v in provenance.items()),
                "sample provenance differs from checked sources")
        if kind == "original":
            _verify_intake(actual["input_verification"], index, routes)
        else:
            require(_same_json(actual["input_verification"], SYNTHETIC_RECEIPT), "synthetic receipt is missing")
        assets = manifest["assets"]
        require(isinstance(assets, dict) and set(assets) == set(routes), "sample route inventory differs")
        require({p.name for p in root.iterdir()} == {"sample.json", "images"},
                "unexpected or missing sample files")
        images = root / "images"
        require(not images.is_symlink() and images.is_dir(), "images must be a direct directory")
        by_id = {a["id"]: a for a in index["assets"]}
        approved_hashes = {a["sha256"] for a in index["assets"]}
        size = SYNTHETIC_SIZE if kind == "synthetic" else ORIGINAL_SIZE
        names = set()
        for route, entry in assets.items():
            if checkpoint:
                checkpoint()
            require(isinstance(entry, dict) and set(entry) == {"path", "sha256", "bytes", "width", "height"},
                    "invalid asset entry")
            digest = entry["sha256"]
            require(isinstance(digest, str) and _support.SHA256.fullmatch(digest)
                    and entry["path"] == f"images/{digest}.png", "asset paths must be content-addressed PNGs")
            require(all(type(entry[k]) is int and entry[k] > 0 for k in ("bytes", "width", "height"))
                    and (entry["width"], entry["height"]) == size, "asset dimensions or byte count differ")
            if kind == "original":
                expected = by_id[routes[route]]
                require((entry["bytes"], digest) == (expected["bytes"], expected["sha256"]),
                        "original identity differs from approved review index")
            else:
                require(digest not in approved_hashes, "synthetic input cannot use an original identity")
            name = digest + ".png"
            require(name not in names, "work sample must contain four distinct PNGs" if schema == SCHEMA else "joined sample requires fourteen distinct PNGs")
            names.add(name)
            data = _regular_bytes(images / name)
            require(sha256(data).hexdigest() == digest, "PNG SHA-256 mismatch")
            require((len(data), *png_info(data)) == (entry["bytes"], *size), "PNG size or dimensions mismatch")
        require(len(names) == len(routes) and {p.name for p in images.iterdir()} == names,
                "unexpected or missing image files")
        return manifest
    except InterruptedError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, SampleError):
            raise
        raise SampleError("sample could not be read or parsed") from exc


def main(argv=None, *, prepare_fn=prepare_sample, verify_fn=verify_sample, schema=SCHEMA, description=__doc__):
    parser = argparse.ArgumentParser(description=description)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="Create a new private work sample directory")
    inputs = prepare.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--asset-root", type=Path, action="append", default=[])
    inputs.add_argument("--synthetic", action="store_true")
    prepare.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("verify", help="Verify a prepared work sample")
    verify.add_argument("sample", type=Path)
    args = parser.parse_args(argv)
    try:
        path = prepare_fn(args.output, args.asset_root, synthetic=args.synthetic) \
            if args.command == "prepare" else args.sample
        manifest = verify_fn(path)
        print(json.dumps({"status": "passed", "schema": schema, "input_kind": manifest["input_kind"],
                          "source_commit": manifest["source_commit"], "routes": len(manifest["assets"]),
                          "unique_pngs": len({a["sha256"] for a in manifest["assets"].values()}),
                          "segments": len(manifest["sequence"]["segments"]),
                          "total_ms": manifest["sequence"]["total_ms"], "manifest": "sample.json",
                          "art_visual_review_performed": False}, ensure_ascii=False))
        return 0
    except SampleError as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
