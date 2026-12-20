"""Prove the v1 portrait atlas cannot be selected as a plate or a clip step."""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile


def check_routes(binary: Path, package: Path, shader: Path) -> None:
    header = struct.Struct("<8sQ64s")
    raw = package.read_bytes()
    magic, size, digest = header.unpack_from(raw)
    start = header.size + size
    manifest = raw[header.size:start]
    if magic != b"FLOATMT1" or hashlib.sha256(manifest).hexdigest().encode() != digest:
        raise ValueError("expected a valid float package")
    rig = json.loads(manifest)["rig"]
    atlas = rig["portrait"]
    targets = [("faces", i) for i in range(len(rig["faces"]))]
    targets.extend(("tracks", key) for key in rig["tracks"])
    with tempfile.TemporaryDirectory() as folder:
        candidate = Path(folder) / "invalid.avatar"
        for section, key in targets:
            doc = json.loads(manifest)
            if section == "faces":
                doc["rig"][section][key] = atlas
            else:
                doc["rig"][section][key][0][0] = atlas
            # Keep the digest correct so the test reaches route validation.
            data = json.dumps(doc, separators=(",", ":")).encode()
            with candidate.open("wb") as output:
                output.write(header.pack(magic, len(data), hashlib.sha256(data).hexdigest().encode()))
                output.write(data)
                output.write(memoryview(raw)[start:])
            result = subprocess.run([binary, candidate, shader, folder], capture_output=True, timeout=30)
            if (result.returncode != 8 or b"rejected float image" not in result.stderr
                    or any(Path(folder).glob("*.bgra"))):
                raise AssertionError((section, key, result.returncode, result.stderr))
    print(f"PASS {len(targets)} invalid portrait routes rejected before frame output")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    check_routes(args.binary.resolve(), args.package, Path(__file__).with_name("Audit.metal"))
