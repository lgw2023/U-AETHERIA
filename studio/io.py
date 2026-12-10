"""Deterministic file identities and read-only source import."""
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import stat
import unicodedata
import zipfile
import zlib

from PIL import Image
from psd_tools import PSDImage

MAX_FILE = 100_000_000


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def read_json(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def constant(value):
        raise ValueError(f"non-finite JSON number: {value}")

    return json.loads(data, object_pairs_hook=pairs, parse_constant=constant)


def relative(name):
    if (not name or any(c in name for c in "\\:\x00") or
            any(item in ("", ".", "..") for item in name.split("/"))):
        raise ValueError(f"unsafe relative path: {name!r}")
    return PurePosixPath(name)


def zip_members(archive):
    members = {}
    aliases = set()
    for info in archive.infolist():
        name = str(relative(info.filename.removesuffix("/")))
        alias = unicodedata.normalize("NFC", name).casefold()
        mode = stat.S_IFMT(info.external_attr >> 16)
        if (alias in aliases or mode not in (0, stat.S_IFREG, stat.S_IFDIR)
                or info.flag_bits & 1 or info.file_size > MAX_FILE):
            raise ValueError(f"unsafe or ambiguous archive member: {name}")
        aliases.add(alias)
        if not info.is_dir():
            members[name] = info
    if len(members) > 4096 or sum(i.file_size for i in members.values()) > 500_000_000:
        raise ValueError("archive exceeds import limits")
    return members


def verified(path, expected):
    if path.stat().st_size > MAX_FILE:
        raise ValueError(f"source too large: {path.name}")
    data = path.read_bytes()
    if digest(data) != expected:
        raise ValueError(f"source SHA-256 mismatch: {path.name}")
    return data


class Sources:
    def __init__(self, root, definitions):
        self.root = root.resolve()
        self.definitions = definitions
        self.blobs = {}

    def data(self, name):
        source = self.definitions[name]
        key = (source["file"], source["sha256"])
        if key not in self.blobs:
            path = (self.root / relative(source["file"])).resolve()
            if not path.is_relative_to(self.root):
                raise ValueError(f"source escapes input root: {name}")
            self.blobs[key] = verified(path, source["sha256"])
        data = self.blobs[key]
        if "member" in source:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                members = zip_members(archive)
                member = str(relative(source["member"]))
                if member not in members:
                    raise ValueError(f"missing archive member: {member}")
                data = archive.read(members[member])
                if digest(data) != source["member_sha256"]:
                    raise ValueError(f"member SHA-256 mismatch: {name}")
        return data

    def bitmap(self, name):
        source = self.definitions[name]
        raw = self.data(name)
        offset = tuple(source.get("offset", (0, 0)))
        if "layer" in source:
            doc = PSDImage.open(io.BytesIO(raw))
            if doc.width * doc.height > 16_777_216:
                raise ValueError(f"PSD canvas exceeds import limits: {name}")
            matches = [layer for layer in doc.descendants()
                       if layer.kind == "pixel" and layer.name == source["layer"]]
            if len(matches) != 1:
                raise ValueError(f"missing or ambiguous PSD pixel layer: {name}")
            layer = matches[0]
            if (layer.left, layer.top) != offset:
                raise ValueError(f"PSD offset mismatch: {name}")
            image = layer.topil().convert("RGBA")
        else:
            with Image.open(io.BytesIO(raw)) as decoded:
                if (decoded.format != "PNG" or decoded.mode != "RGBA"
                        or decoded.width * decoded.height > 16_777_216):
                    raise ValueError(f"expected RGBA8 PNG within import limits: {name}")
                image = decoded.copy()
        if "rgba_sha256" in source and digest(image.tobytes()) != source["rgba_sha256"]:
            raise ValueError(f"decoded RGBA identity mismatch: {name}")
        return image, offset


def decode_sidecar(data, length):
    reader = zlib.decompressobj()
    try:
        output = reader.decompress(data, length + 1)
    except zlib.error as error:
        raise ValueError("broken transparent RGB sidecar") from error
    if len(output) != length or not reader.eof or reader.unused_data or reader.unconsumed_tail:
        raise ValueError("transparent RGB length, terminator or trailing data mismatch")
    return output


def png_bytes(image):
    data = io.BytesIO()
    image.save(data, "PNG", compress_level=6)
    return data.getvalue()
