"""Attach registered, externally authored motion crops to an accepted v1 package."""
import argparse
import hashlib
import io
import json
import struct
from pathlib import Path

from PIL import Image

SOURCES = {
    "6684f87a357dd47528ca8f22ac4daa6965567c64be3c708482c458b6c6f7027b": "AB",
    "fb8de74db2945348d19ae01df1168048f3b3c81daf37b218f9933df5da4ef3d5": "C",
}
# Original crop size, frame count, SHA-256 over the ordered binary PNG digests.
TRACKS = {
    "A": (520, 640, 48, "d85c102c454d099c398f19a4bc0b8b48cd366a47e5088d3a60a1400fd7777043"),
    "B": (400, 456, 32, "0f72b872916f8aac00c4bb9553dcd73fb5264569db7a488d326279045920e281"),
    "C": (400, 568, 48, "3e4ef13fc6e03c2ea4c6e0933de0382bb3dd65a8207884f7766718457ad8f75b"),
}


def pages(root, key):
    w, h, count, expected = TRACKS[key]
    frames = [(root / key / "frames" / f"{i:02}.png").read_bytes() for i in range(count)]
    if hashlib.sha256(b"".join(hashlib.sha256(b).digest() for b in frames)).hexdigest() != expected:
        raise ValueError(f"unregistered frames in {key}")
    for first in range(0, count, 8):
        page = Image.new("RGBA", (w * 2, h))
        for i, data in enumerate(frames[first:first + 8]):
            with Image.open(io.BytesIO(data)) as img:
                if img.size != (w, h) or img.mode != "RGBA":
                    raise ValueError(f"invalid crop in {key}")
                tile = img.resize((w // 2, h // 2), Image.Resampling.LANCZOS)
                page.paste(tile, (i % 4 * tile.width, i // 4 * tile.height))
        yield page


def build(source, art, target):
    raw = source.read_bytes()
    tracks = SOURCES.get(hashlib.sha256(raw).hexdigest())
    if not tracks:
        raise ValueError("unregistered base package")
    start = 80 + int.from_bytes(raw[8:16], "little")
    doc = json.loads(raw[80:start])
    payload = bytearray(raw[start:])
    doc["version"] = 2
    doc["insets"] = []
    for key in tracks:
        for page in pages(art, key):
            buf = io.BytesIO()
            page.save(buf, "PNG")
            data = buf.getvalue()
            doc["insets"].append([len(payload), len(data), hashlib.sha256(data).hexdigest(), *page.size])
            payload.extend(data)
    index = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    with target.open("xb") as out:
        out.write(struct.pack("<8sQ64s", raw[:8], len(index), hashlib.sha256(index).hexdigest().encode()))
        out.write(index)
        out.write(payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("art", type=Path, help="extracted A, B and C folders")
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    build(args.source, args.art, args.target)
