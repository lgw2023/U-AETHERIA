"""Run the native loader against altered, re-indexed motion packages."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import tempfile

from PIL import Image


def invalid(raw, case):
    magic, length = struct.unpack_from("<8sQ", raw)
    doc = json.loads(raw[80:80 + length])
    payload = bytearray(raw[80 + length:])
    pages = doc["insets"]
    if case == "omit":
        del doc["insets"]
    elif case == "short":
        pages.pop()
    elif case == "duplicate":
        pages[2] = pages[1]
    elif case == "version":
        doc["version"] = 1
    elif case == "range":
        pages[-1][1] += 1
    elif case == "extent":
        pages[0][3] += 1
    elif case == "surface":
        a, b = doc["rig"]["faces"][:2] if "rig" in doc else ("workW01", "workE01")
        images = doc["images"]
        images[a], images[b] = images[b], images[a]
    elif case == "tamper":
        payload[pages[0][0] + 16] ^= 1
    else:
        # Preserve all offsets and digests after re-encoding. The missing
        # contact or wrong frame order must still prevent activation.
        page = pages[-1 if case == "rear" else 0]
        offset, size = page[:2]
        img = Image.open(io.BytesIO(payload[offset:offset + size])).convert("RGBA")
        w, h = img.width // 4, img.height // 2
        if case == "swap":
            a, b = img.crop((0, 0, w, h)), img.crop((w, 0, w * 2, h))
            img.paste(b, (0, 0))
            img.paste(a, (w, 0))
        else:
            img.paste((0, 0, 0, 0), (w * 3, h, w * 4, h * 2))
        out = io.BytesIO()
        img.save(out, "PNG")
        data = out.getvalue()
        payload[offset:offset + size] = data
        page[1:3] = [len(data), hashlib.sha256(data).hexdigest()]
        for row in pages:
            if row[0] > offset:
                row[0] += len(data) - size
    index = json.dumps(doc, separators=(",", ":")).encode()
    header = struct.pack("<8sQ64s", magic, len(index), hashlib.sha256(index).hexdigest().encode())
    return header + index + payload


def run(loader, package):
    raw = package.read_bytes()
    cases = ["omit", "short", "duplicate", "version", "range", "extent", "surface", "tamper", "arm", "swap"]
    if raw.startswith(b"FLOATMT1"):
        cases.append("rear")
    subprocess.run([loader, package], check=True, timeout=20)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "invalid.avatar"
        for case in cases:
            path.write_bytes(invalid(raw, case))
            result = subprocess.run([loader, path], capture_output=True, timeout=20)
            if result.returncode != 8 or b"rejected" not in result.stderr:
                raise RuntimeError((case, result.returncode, result.stderr))
            if case in ("arm", "rear") and b"motion occlusion" not in result.stderr:
                raise RuntimeError((case, result.stderr))
            print(package.name, case, result.stderr.decode().strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("loader", type=Path)
    parser.add_argument("packages", nargs="+", type=Path)
    args = parser.parse_args()
    for source in args.packages:
        run(args.loader.resolve(), source)
