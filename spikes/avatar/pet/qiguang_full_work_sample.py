"""Assemble and verify one private work outfit sample using the approved joined motion sample."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil

if __package__:
    from . import qiguang_joined_work_sample as motion, qiguang_sample as sample
else:
    import qiguang_joined_work_sample as motion, qiguang_sample as sample

SCHEMA = "qiguang-full-work-sample/v1"
INDEX = motion.work.INDEX.with_name("qiguang-work-expression-sources.json")
INDEX_DIGEST = "919345bcc9cb20411319d240c8390bc4008b34b873cc5eb47248b1724f028d69"


def source_rows():
    data = sample._regular_bytes(INDEX, limit=16384)
    sample.require(sha256(data).hexdigest() == INDEX_DIGEST, "work expression index changed")
    return json.loads(data)["entries"]


def descriptor(rows):
    return dict(schema=SCHEMA, motion="motion/sample.json", expression_index_sha256=INDEX_DIGEST,
                expressions={r["route"]: ("motion/images/" + r["sha256"] + ".png" if r["id"] == "W01"
                                          else "expressions/" + r["filename"]) for r in rows})


def verify_sample(path, *, checkpoint=None):
    path = Path(path)
    root = path.parent
    sample.require(path.name == "sample.json" and not root.is_symlink() and
                   not root.resolve().is_relative_to(sample.REPOSITORY), "invalid complete sample directory")
    rows = source_rows()
    expected = descriptor(rows)
    actual = json.loads(sample._regular_bytes(path, limit=16384), object_pairs_hook=sample._json_object)
    sample.require(actual == expected, "unexpected complete work sample mapping or source index")
    require_files(root, {"sample.json", "motion", "expressions"})
    require_files(root / "expressions", {r["filename"] for r in rows if r["id"] != "W01"})
    child = motion.verify_sample(root / expected["motion"], checkpoint=checkpoint)
    neutral = child["assets"]["work/W01"]
    sample.require(child["input_kind"] == "original" and neutral["sha256"] == rows[0]["sha256"] and
                   "motion/" + neutral["path"] == expected["expressions"]["work/W01"], "work W01 dependency mismatch")
    for row in rows[1:]:
        if checkpoint:
            checkpoint()
        data = sample._regular_bytes(root / expected["expressions"][row["route"]], limit=row["bytes"])
        sample.require(len(data) == row["bytes"] and sha256(data).hexdigest() == row["sha256"]
                       and sample.png_info(data) == (1086, 1448), "work expression source mismatch")
    return actual, child


def require_files(folder, expected):
    sample.require(folder.is_dir() and not folder.is_symlink(), "expected a direct sample directory")
    seen = set()
    for p in folder.iterdir():
        sample.require(p.name in expected, "unexpected complete sample member")
        seen.add(p.name)
    sample.require(seen == expected, "missing complete sample member")


def prepare_sample(output, child_path, review_root):
    child = motion.verify_sample(child_path)
    sample.require(child["input_kind"] == "original", "select the original fourteen-source sample")
    dest = sample._output_path(output, [child_path.parent.resolve(), review_root.resolve()])
    rows = source_rows()
    paths = descriptor(rows)
    dest.mkdir(mode=0o700)
    try:
        (dest / "motion/images").mkdir(parents=True)
        (dest / "expressions").mkdir()
        for name in ["sample.json", *(a["path"] for a in child["assets"].values())]:
            sample._write_new(dest / "motion" / name, sample._regular_bytes(child_path.parent / name))
        for row in rows:
            data = sample._regular_bytes(review_root / row["source_path"], limit=row["bytes"])
            target = dest / paths["expressions"][row["route"]]
            if row["id"] == "W01":
                sample.require(data == sample._regular_bytes(target), "review and motion W01 differ")
            else:
                sample._write_new(target, data)
        path = dest / "sample.json"
        sample._write_new(path, (json.dumps(paths, ensure_ascii=False, indent=2) + "\n").encode())
        verify_sample(path)
        return path
    except Exception:
        shutil.rmtree(dest)
        raise


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    make = sub.add_parser("prepare")
    for key in ("motion", "review", "output"):
        make.add_argument("--" + key, type=Path, required=True)
    sub.add_parser("verify").add_argument("sample", type=Path)
    args = cli.parse_args()
    if args.command == "prepare":
        print(prepare_sample(args.output, args.motion, args.review))
    else:
        verify_sample(args.sample)
        print("verified")
