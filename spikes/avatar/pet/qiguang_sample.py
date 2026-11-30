#!/usr/bin/env python3
"""Prepare/verify the private ART-W06 sample, without changing source art.

Original inputs are explicitly selected directories, searched by approved direct
basenames only. A new, repository-external directory receives byte-identical PNGs
deduplicated by SHA-256. Synthetic inputs require an explicit option. This local
sample format is not an Asset/Presentation/Binding production contract.
"""

import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import zlib


REPOSITORY = Path(__file__).resolve().parents[3]
INDEX = REPOSITORY / "docs/art-direction/qiguang-c03-review-index.json"
TIMING_SOURCE = REPOSITORY / "spikes/avatar/art-preview/pose-preview-core.js"
SCHEMA = "qiguang-native-sample/v1"
EXPRESSIONS = tuple(f"E{i:02d}" for i in range(1, 9))
MAX_PNG_BYTES = 20 * 1024 * 1024
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
SYNTHETIC_SIZE = {"full": (186, 248), "half": (543, 512), "cycle": (186, 248)}
ORIGINAL_SIZE = {"full": (1086, 1448), "half": (1086, 1024), "cycle": (1086, 1448)}


class SampleError(ValueError):
    """Invalid sample/input; messages omit machine-specific source paths."""


def require(condition, message):
    if not condition:
        raise SampleError(message)


def _review_module():
    spec = importlib.util.spec_from_file_location(
        "qiguang_review_index", REPOSITORY / "spikes/avatar/art-preview/verify-review-index.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_review_index():
    try:
        index, checks = _review_module().load_index(INDEX)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SampleError("review index or recorded source fields are invalid") from exc
    require(checks["status"] == "passed", "review index source bindings failed")
    return index, checks


def load_cycle():
    """Read the shared JS definition rather than maintaining another timeline."""
    try:
        before = sha256(TIMING_SOURCE.read_bytes()).hexdigest()
        result = subprocess.run(
            ["node", "-e", "process.stdout.write(JSON.stringify(require(process.argv[1]).getScript('cycle-r02-full')))",
             str(TIMING_SOURCE)], check=True, capture_output=True, text=True, timeout=15)
        source = json.loads(result.stdout)
        require(sha256(TIMING_SOURCE.read_bytes()).hexdigest() == before,
                "timing source changed during export")
        steps = source["segments"]
        require(isinstance(steps, list) and len(steps) == 32, "expected 32 R02 segments")
        for step in steps:
            require(re.fullmatch(r"[B-DMPTU][0-9]{2}", step["pose"]) is not None
                    and re.fullmatch(r"[a-z][a-z-]*", step["phase"]) is not None
                    and type(step["durationMs"]) is int and step["durationMs"] > 0,
                    "invalid R02 segment")
        require(source["totalMs"] == sum(s["durationMs"] for s in steps) == 8360,
                "expected an 8360 ms R02 cycle")
        require(source["fallback"] == source["finalPose"] == steps[-1]["pose"] == "P00"
                and steps[0]["pose"] == "P00", "R02 neutral endpoints changed")
        return {"id": "cycle-r02-full", "segments": [
            {"pose": s["pose"], "route": "cycle/" + s["pose"],
             "phase": s["phase"], "duration_ms": s["durationMs"]} for s in steps],
            "total_ms": source["totalMs"]}, before
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, SampleError):
            raise
        raise SampleError("Node could not export the checked R02 timing definition") from exc


def route_index(index, cycle):
    """Keep book.B02 distinct from turnaround.B02; P03 is not a dependency."""
    groups = {g["id"]: g for g in index["groups"]}
    by_id = {a["id"]: a for a in index["assets"]}
    routes = {f"{form}/{eid}": f"{prefix}.{eid}"
              for form, prefix in (("full", "expression"), ("half", "halfbody"))
              for eid in EXPRESSIONS}
    for group, prefix in (("expressions", "expression"), ("halfbody", "halfbody")):
        require(set(groups[group]["assets"]) == {f"{prefix}.{eid}" for eid in EXPRESSIONS},
                "review expression membership changed")
    cycle_ids = {aid.split(".")[1]: aid for aid in groups["cycle-r02"]["assets"]}
    poses = {s["pose"] for s in cycle["segments"]}
    require(len(poses) == 27 and "P03" not in poses and poses <= set(cycle_ids),
            "R02 must use 27 required poses without optional P03")
    routes.update({"cycle/" + pose: cycle_ids[pose] for pose in sorted(poses)})
    require(len(routes) == 43 and all(aid in by_id for aid in routes.values()),
            "incomplete native sample routes")
    identities = {by_id[aid]["sha256"] for aid in routes.values()}
    require(len(identities) == 42 and by_id[routes["full/E02"]]["sha256"] ==
            by_id[routes["cycle/P00"]]["sha256"], "neutral alias or unique asset count changed")
    return routes


def _recipe():
    index, checks = _load_review_index()
    cycle, timing_sha = load_cycle()
    routes = route_index(index, cycle)
    provenance = {
        "review_index": {"path": INDEX.relative_to(REPOSITORY).as_posix(),
                         "sha256": sha256(INDEX.read_bytes()).hexdigest(), "source_checks": checks},
        "timing_source": {"path": TIMING_SOURCE.relative_to(REPOSITORY).as_posix(),
                          "sha256": timing_sha, "export": "getScript('cycle-r02-full')"},
        "semantic_routes": routes,
        "art_visual_review_performed": False, "original_files_modified": False,
    }
    return index, cycle, routes, provenance


def _regular_bytes(path, *, limit=MAX_PNG_BYTES):
    try:
        require(not path.is_symlink(), "symlinks are not accepted")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit,
                    "input must be a bounded regular file")
            data = stream.read(limit + 1)
        require(0 < len(data) <= limit, "input file exceeds its size limit")
        return data
    except OSError as exc:
        raise SampleError("a required regular file could not be read") from exc


def png_info(data):
    """Check PNG chunks/CRCs and inflate all RGBA scanlines, including Adam7."""
    require(data[:8] == b"\x89PNG\r\n\x1a\n", "invalid PNG signature")
    position, header, payload, ended, idat_finished = 8, None, [], False, False
    while position < len(data):
        require(position + 12 <= len(data), "truncated PNG chunk")
        size, = struct.unpack_from(">I", data, position)
        end = position + 12 + size
        require(end <= len(data), "truncated PNG data")
        kind = data[position + 4:position + 8]
        body = data[position + 8:end - 4]
        crc, = struct.unpack_from(">I", data, end - 4)
        require(re.fullmatch(rb"[A-Za-z]{4}", kind) and not kind[2] & 32, "invalid PNG chunk type")
        require(zlib.crc32(kind + body) == crc, "PNG chunk CRC mismatch")
        if header is None:
            require(kind == b"IHDR" and size == 13, "PNG must start with IHDR")
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IHDR":
            raise SampleError("duplicate PNG header")
        elif kind == b"IDAT":
            require(not idat_finished, "nonconsecutive PNG image chunks")
            payload.append(body)
        elif kind == b"IEND":
            require(size == 0 and end == len(data), "invalid PNG end")
            ended = True
            break
        else:
            require(kind[0] & 32 or kind == b"PLTE", "unknown critical PNG chunk")
            require(kind != b"PLTE" or (not payload and size > 0 and size % 3 == 0 and size <= 768),
                    "invalid PNG palette chunk")
            idat_finished = bool(payload)
        position = end
    require(header is not None and ended and payload, "incomplete PNG")
    width, height, depth, color, compression, filtering, interlace = header
    require(0 < width * height <= 4 * 1024 * 1024 and width > 0 and height > 0
            and (depth, color, compression, filtering) == (8, 6, 0, 0)
            and interlace in (0, 1), "expected bounded 8-bit RGBA PNG")
    passes = [(0, 0, 1, 1)] if not interlace else [
        (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
        (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]
    rows = []
    for x, y, dx, dy in passes:
        columns, count = max(0, (width - x + dx - 1) // dx), max(0, (height - y + dy - 1) // dy)
        if columns and count:
            rows.extend([columns * 4 + 1] * count)
    length = sum(rows)
    try:
        decoder = zlib.decompressobj()
        pixels = decoder.decompress(b"".join(payload), length + 1)
        require(len(pixels) == length and decoder.eof and not decoder.unused_data
                and not decoder.unconsumed_tail, "PNG scanline size mismatch")
    except zlib.error as exc:
        raise SampleError("PNG image data could not be inflated") from exc
    offset = 0
    for stride in rows:
        require(pixels[offset] <= 4, "invalid PNG row filter")
        offset += stride
    return width, height


def _synthetic_png(width, height, seed):
    """A conspicuous geometric fixture, not a replacement character drawing."""
    def chunk(kind, value):
        return struct.pack(">I", len(value)) + kind + value + struct.pack(">I", zlib.crc32(kind + value))

    color = bytes(((31 + seed * 37) % 230 + 20, (53 + seed * 67) % 230 + 20,
                   (97 + seed * 71) % 230 + 20, 255))
    margin = width // 5
    transparent = b"\0" * (width * 4 + 1)
    interior = b"\0" + b"\0" * margin * 4 + color * (width - 2 * margin) + b"\0" * margin * 4
    # An asymmetric stripe makes mirroring/cropping mistakes visible in fixtures.
    stripe = b"\0" + b"\0" * margin * 4 + b"\xff\xff\xff\xff" * (width // 8) + \
        color * (width - 2 * margin - width // 8) + b"\0" * margin * 4
    rows = [transparent if y < height // 10 or y >= 9 * height // 10 else
            stripe if height // 3 <= y < height // 2 else interior for y in range(height)]
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


def _input_roots(roots):
    checked = []
    for item in roots:
        path = Path(item).expanduser()
        require(not path.is_symlink() and path.is_dir(), "asset roots must be direct existing directories")
        path = path.resolve()
        require(not path.is_relative_to(REPOSITORY), "original asset roots must be outside the repository")
        if path not in checked:
            checked.append(path)
    return checked


def _original_inputs(index, routes, roots):
    selected = {**index, "groups": [{"id": "native-sample", "assets": sorted(set(routes.values()))}]}
    receipt = _review_module().inspect_assets(selected, roots, ["native-sample"])
    require(receipt["status"] == "verified" and receipt["required_missing"] == 0,
            "required originals are missing, unreadable, conflicting, or differ from approved hashes")
    inputs = {}
    for record in receipt["results"]:
        match = record["matches"][0]
        data = _regular_bytes(roots[match["root"] - 1] / match["filename"])
        digest = sha256(data).hexdigest()
        require(len(data) == record["expected"]["bytes"] and digest == record["expected"]["sha256"],
                "original changed after input verification")
        inputs[record["id"]] = data
    return inputs, receipt


def _output_path(output, roots=()):
    candidate = Path(output).expanduser()
    require(not candidate.is_symlink() and not candidate.exists(), "output must be a new directory")
    path = candidate.resolve()
    require(not path.is_relative_to(REPOSITORY), "output must be outside the repository")
    require(all(not path.is_relative_to(root) and not root.is_relative_to(path) for root in roots),
            "output must be separate from original asset directories")
    return path


def _write_new(path, data):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
        stream.write(data)


def prepare_sample(output, asset_roots=(), *, synthetic=False):
    """Return a new sample.json Path; existing outputs and mixed input kinds fail."""
    require(type(synthetic) is bool and bool(synthetic) != bool(asset_roots),
            "choose exactly one of explicit asset roots or synthetic inputs")
    roots = _input_roots(asset_roots)
    destination = _output_path(output, roots)
    index, cycle, routes, provenance = _recipe()
    by_id = {a["id"]: a for a in index["assets"]}
    if synthetic:
        unique = {digest: seed for seed, digest in enumerate(sorted({by_id[a]["sha256"] for a in routes.values()}))}
        inputs = {aid: _synthetic_png(*SYNTHETIC_SIZE[route.split("/")[0]], unique[by_id[aid]["sha256"]])
                  for route, aid in routes.items()}
        provenance["input_verification"] = {"status": "synthetic", "original_files_read": 0,
                                             "generator": "rgba-geometric-v1"}
    else:
        inputs, receipt = _original_inputs(index, routes, roots)
        provenance["input_verification"] = receipt
    assets, images = {}, {}
    sizes = SYNTHETIC_SIZE if synthetic else ORIGINAL_SIZE
    for route, aid in routes.items():
        data = inputs[aid]
        digest = sha256(data).hexdigest()
        if digest not in images:
            require(png_info(data) == sizes[route.split("/")[0]], "PNG dimensions differ from the selected form")
            images[digest] = data
        width, height = sizes[route.split("/")[0]]
        assets[route] = {"path": f"images/{digest}.png", "sha256": digest, "bytes": len(data),
                         "width": width, "height": height}
    require(len(images) == 42, "sample must contain exactly 42 distinct PNGs")
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPOSITORY, text=True, timeout=5).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise SampleError("source commit could not be identified") from exc
    manifest = {"schema": SCHEMA, "input_kind": "synthetic" if synthetic else "original",
                "source_commit": commit, "assets": assets, "neutral": "full/E02",
                "expressions": {form: {eid: f"{form}/{eid}" for eid in EXPRESSIONS} for form in ("full", "half")},
                "cycle": cycle, "provenance": provenance}
    created = False
    try:
        destination.mkdir(mode=0o700, parents=True, exist_ok=False)
        created = True
        (destination / "images").mkdir(mode=0o700)
        for digest, data in images.items():
            _write_new(destination / "images" / (digest + ".png"), data)
        sample = destination / "sample.json"
        _write_new(sample, (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode())
        verify_sample(sample)
        return sample
    except (OSError, ValueError) as exc:
        if created:
            shutil.rmtree(destination)
        if isinstance(exc, SampleError):
            raise
        raise SampleError("the new private sample directory could not be created") from exc


def prepare_synthetic(output):
    return prepare_sample(output, synthetic=True)


def _verify_intake(receipt, index, routes):
    require(isinstance(receipt, dict) and receipt.get("status") == "verified"
            and receipt.get("required_missing") == 0 and receipt.get("semantic_assets") == 43
            and receipt.get("required_semantic_assets") == 43 and receipt.get("unique_sha256") == 42
            and receipt.get("counts") == {"verified": 43, "missing": 0, "mismatch": 0, "conflict": 0},
            "original sample requires a complete successful intake receipt")
    records, root_count = receipt.get("results"), receipt.get("roots_supplied")
    require(isinstance(records, list) and len(records) == 43
            and type(root_count) is int and root_count > 0, "invalid original intake inventory")
    by_id = {a["id"]: a for a in index["assets"]}
    names_by_identity = {}
    for asset in by_id.values():
        names_by_identity.setdefault(asset["sha256"], set()).update(
            [asset["filename"], *[a["filename"] for a in asset.get("aliases", [])]])
    seen, read_files = set(), set()
    for record in records:
        require(isinstance(record, dict) and record.get("id") in set(routes.values()),
                "unregistered intake semantic asset")
        aid = record["id"]
        require(aid not in seen and record.get("required") is True and record.get("status") == "verified",
                "duplicate or unverified intake asset")
        seen.add(aid)
        expected = {k: by_id[aid][k] for k in ("bytes", "sha256")}
        require(record.get("expected") == expected, "intake identity differs from review index")
        matches = record.get("matches")
        require(isinstance(matches, list) and matches, "intake asset has no verified file")
        for match in matches:
            require(isinstance(match, dict) and type(match.get("root")) is int
                    and 1 <= match["root"] <= root_count and match.get("status") == "read"
                    and isinstance(match.get("filename"), str)
                    and match["filename"] in names_by_identity[expected["sha256"]]
                    and all(match.get(k) == v for k, v in expected.items()), "invalid intake file identity")
            read_files.add((match["root"], match["filename"]))
    require(seen == set(routes.values()) and receipt.get("files_read") == receipt.get("files_checked") == len(read_files),
            "intake file counts do not match its records")


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON object key")
        result[key] = value
    return result


def verify_sample(sample_path, *, checkpoint=None):
    """Return the checked manifest; check identities, PNG data, routes and timing."""
    path = Path(sample_path).expanduser()
    require(not path.parent.is_symlink(), "sample directory must not be a symlink")
    root = path.parent.resolve()
    require(not root.is_relative_to(REPOSITORY), "sample must be outside the repository")
    try:
        manifest = json.loads(_regular_bytes(path, limit=2 * 1024 * 1024), object_pairs_hook=_json_object)
        require(isinstance(manifest, dict) and manifest.get("schema") == SCHEMA, "unknown sample schema")
        kind = manifest.get("input_kind")
        require(kind in ("original", "synthetic"), "sample must declare original or synthetic inputs")
        require(isinstance(manifest.get("source_commit"), str)
                and re.fullmatch(r"[0-9a-f]{40}", manifest["source_commit"]), "invalid source commit")
        index, cycle, routes, provenance = _recipe()
        require(manifest["cycle"] == cycle, "sample timing differs from the shared R02 definition")
        require(manifest["neutral"] == "full/E02" and manifest["expressions"] == {
            form: {eid: f"{form}/{eid}" for eid in EXPRESSIONS} for form in ("full", "half")},
            "neutral or expression mapping differs")
        for key, value in provenance.items():
            require(manifest["provenance"][key] == value, "sample provenance differs from checked sources")
        source_receipt = manifest["provenance"]["input_verification"]
        if kind == "original":
            _verify_intake(source_receipt, index, routes)
        else:
            require(source_receipt == {"status": "synthetic", "original_files_read": 0,
                                       "generator": "rgba-geometric-v1"}, "synthetic receipt is missing")
        assets = manifest["assets"]
        require(isinstance(assets, dict) and set(assets) == set(routes), "sample route inventory differs")
        by_id = {a["id"]: a for a in index["assets"]}
        images = root / "images"
        require(not images.is_symlink() and images.is_dir(), "images must be a direct directory")
        checked, names = {}, set()
        for route, entry in assets.items():
            if checkpoint:
                checkpoint()
            require(isinstance(entry, dict) and set(entry) == {"path", "sha256", "bytes", "width", "height"},
                    "invalid asset entry")
            digest = entry["sha256"]
            require(isinstance(digest, str) and SHA256.fullmatch(digest)
                    and entry["path"] == f"images/{digest}.png", "asset paths must be content-addressed PNGs")
            require(all(type(entry[k]) is int and entry[k] > 0 for k in ("bytes", "width", "height")),
                    "invalid asset dimensions or byte count")
            size = (SYNTHETIC_SIZE if kind == "synthetic" else ORIGINAL_SIZE)[route.split("/")[0]]
            require((entry["width"], entry["height"]) == size, "asset form dimensions differ")
            if kind == "original":
                expected = by_id[routes[route]]
                require((entry["bytes"], digest) == (expected["bytes"], expected["sha256"]),
                        "original identity differs from approved review index")
            if digest not in checked:
                data = _regular_bytes(images / (digest + ".png"))
                require(sha256(data).hexdigest() == digest, "PNG SHA-256 mismatch")
                checked[digest] = (len(data), *png_info(data))
            require(checked[digest] == (entry["bytes"], *size), "PNG size or dimensions mismatch")
            names.add(digest + ".png")
        require(len(checked) == 42 and assets["full/E02"] == assets["cycle/P00"],
                "expected 42 PNGs and the byte-identical neutral alias")
        require({p.name for p in images.iterdir()} == names, "unexpected or missing image files")
        return manifest
    except InterruptedError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, SampleError):
            raise
        raise SampleError("sample could not be read or parsed") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="Create a new private native sample directory")
    inputs = prepare.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--asset-root", type=Path, action="append", default=[])
    inputs.add_argument("--synthetic", action="store_true")
    prepare.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("verify", help="Verify a previously prepared sample")
    verify.add_argument("sample", type=Path)
    args = parser.parse_args(argv)
    try:
        path = prepare_sample(args.output, args.asset_root, synthetic=args.synthetic) \
            if args.command == "prepare" else args.sample
        manifest = verify_sample(path)
        print(json.dumps({"status": "passed", "schema": SCHEMA, "input_kind": manifest["input_kind"],
                          "source_commit": manifest["source_commit"], "routes": len(manifest["assets"]),
                          "unique_pngs": len({a["sha256"] for a in manifest["assets"].values()}),
                          "segments": len(manifest["cycle"]["segments"]), "total_ms": manifest["cycle"]["total_ms"],
                          "manifest": "sample.json", "art_visual_review_performed": False}, ensure_ascii=False))
        return 0
    except SampleError as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
