"""Local, immutable texture revisions tied to one compiled model manifest."""
from base64 import b64decode
from io import BytesIO
import os
import re
from tempfile import NamedTemporaryFile

import numpy as np
from PIL import Image

from .io import digest, json_bytes, read_json
from .panel_preview import encode

LIMIT = 24_000_000


def texture(data, size):
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        if image.size != size or image.is_animated or image.width * image.height > 4_194_304:
            raise ValueError("裁片须为同尺寸静态 PNG，最多 4194304 像素")
        return np.asarray(image.convert("RGBA"))


def resolve(files, data, *, fit=False):
    """Accept only visible layers, keeping their original registered coverage."""
    if not isinstance(data, dict) or data.get("base") != digest(files["manifest.json"]):
        raise ValueError("版本与当前模型的素材摘要不匹配")
    parts = {part["id"]: part for part in read_json(files["geometry.json"])["parts"]
             if part["ownership"] != "hidden" and part["occupied_pixels"]}
    if data.get("format") != 1 or data.get("selected") not in parts:
        raise ValueError("未知版本格式或部件")
    name = data.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64:
        raise ValueError("请填写 1–64 字的版本名")
    patches = data.get("patches")
    if not isinstance(patches, dict) or len(patches) > 64:
        raise ValueError("每版最多 64 个替换裁片")
    output = {}
    pixels = 0
    for key, payload in patches.items():
        if key not in parts or not isinstance(payload, str):
            raise ValueError("仅可替换当前模型的可见部件")
        part = parts[key]
        x, y, r, b = part["bounds"]
        size = r-x, b-y
        pixels += size[0]*size[1]
        if pixels > 8_388_608:
            raise ValueError("替换裁片总面积超出限制")
        ref = texture(files[part["texture"]], size)
        patch = texture(b64decode(payload, validate=True), size)
        if fit and key == data["selected"]:
            # Only transfer supported material. Revealed areas keep their backing.
            overlap = (ref[..., 3] > 0) & (patch[..., 3] >= ref[..., 3])
            if not overlap.any():
                raise ValueError("配准结果没有足够的对应材质")
            merged = ref.copy()
            merged[overlap, :3] = patch[overlap, :3]
            patch = merged
        if not np.array_equal(ref[..., 3], patch[..., 3]):
            raise ValueError(f"{key} 的透明轮廓不同，请先配准并保持原 Alpha")
        if not np.array_equal(ref[ref[..., 3] > 0], patch[ref[..., 3] > 0]):
            output[key] = encode(patch)
    result = dict(format=1, name=name.strip(), base=data["base"], selected=data["selected"],
                  patches=output)
    if len(json_bytes(result)) > LIMIT:
        raise ValueError("版本文件过大")
    return result


def save(folder, model):
    if not model["patches"]:
        raise ValueError("当前版本没有修改")
    data = json_bytes(model)
    key = digest(data)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (key + ".json")
    if target.exists():
        if target.read_bytes() != data:
            raise ValueError("已有版本摘要不符")
        return key
    # Publish only a complete revision. No replace or delete API.
    with NamedTemporaryFile(dir=folder) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
        os.link(stream.name, target)
    return key


def load(folder, key):
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("未知版本")
    path = folder / (key + ".json")
    if path.is_symlink() or path.stat().st_size > LIMIT:
        raise ValueError("无效版本文件")
    data = path.read_bytes()
    if digest(data) != key:
        raise ValueError("版本完整性检查失败")
    return read_json(data)


def versions(folder):
    rows = []
    for file in sorted(folder.glob("*.json"), key=lambda x: x.stat().st_mtime_ns, reverse=True):
        try:
            model = load(folder, file.stem)
            rows.append(dict(id=file.stem, name=model["name"], parts=len(model["patches"]),
                             layers=sorted(model["patches"])))
        except (ValueError, KeyError, OSError, TypeError):
            continue
    return rows
