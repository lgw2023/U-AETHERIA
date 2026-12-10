"""Read-only source inventory and tentative semantic/pivot proposals."""
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile

from PIL import Image
from psd_tools import PSDImage

from .io import MAX_FILE, digest, zip_members

SEMANTIC = (
    ("iris", r"iris|pupil|瞳"), ("lid", r"eyelid|lash|睫|眼睑"),
    ("hair", r"hair|fringe|发"), ("mouth", r"mouth|嘴"), ("head", r"face|head|脸"),
    ("torso", r"torso|body|躯干"), ("limb", r"arm|leg|hand|手|腿"),
    ("clothing", r"coat|shirt|skirt|裙"), ("accessory", r"ribbon|hat|饰"),
)


def candidate(name, bbox):
    match = next((kind for kind, pattern in SEMANTIC if re.search(pattern, name, re.I)), None)
    pivot = None
    if bbox:
        x, y, right, bottom = bbox
        pivot = [(x + right) / 2, (y + bottom) / 2]
    return dict(semantic=match or "unspecified", semantic_status="inferred" if match else "unknown",
                pivot=pivot, pivot_status="inferred" if pivot else "unknown",
                hidden_structure="unknown")


def describe(name, data):
    suffix = Path(name).suffix.lower()
    output = {"file": name, "bytes": len(data), "sha256": digest(data)}
    if suffix == ".png":
        with Image.open(BytesIO(data)) as image:
            if image.format != "PNG" or image.width * image.height > 16_777_216:
                raise ValueError(f"invalid PNG: {name}")
            bounds = image.convert("RGBA").getbbox()
            output.update(size=image.size, mode=image.mode, alpha_bounds=bounds, **candidate(name, bounds))
    elif suffix == ".psd":
        doc = PSDImage.open(BytesIO(data))
        if doc.width * doc.height > 16_777_216:
            raise ValueError(f"PSD canvas exceeds import limits: {name}")
        output.update(size=doc.size, layers=[
            dict(name=layer.name, kind=layer.kind, bounds=layer.bbox,
                 **candidate(layer.name, layer.bbox)) for layer in doc.descendants()
        ])
    return output


def inventory(path):
    if path.stat().st_size > MAX_FILE:
        raise ValueError("input too large")
    data = path.read_bytes()
    output = describe(path.name, data)
    if path.suffix.lower() == ".zip":
        with ZipFile(BytesIO(data)) as archive:
            output["members"] = [describe(name, archive.read(info))
                                 if Path(name).suffix.lower() in (".png", ".psd")
                                 else {"file": name, "bytes": info.file_size}
                                 for name, info in sorted(zip_members(archive).items())]
    return output
