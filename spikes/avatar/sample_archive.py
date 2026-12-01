"""Read a single frozen outfit sample into a private, task-scoped directory."""
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import unicodedata
import zipfile
import zlib

from pet import qiguang_full_work_sample as full, qiguang_joined_work_sample as work, qiguang_sample as base

MAX_ZIP = 64 << 20
MAX_MEMBERS = 64
MAX_ITEM = 2 << 20
MAX_TOTAL = 64 << 20
BLOCK = 64 << 10
GUIDANCE = "请选择当前衣装的完整样本 ZIP 或 sample.json（工作装也支持十四源样本）"


def members(archive, *, max_members=MAX_MEMBERS, max_item=MAX_ITEM):
    infos = archive.infolist()
    base.require(len(infos) <= max_members, "ZIP 成员过多")
    files, dirs, seen, spellings = {}, set(), set(), {}
    total = 0
    for info in infos:
        raw = info.orig_filename
        directory = info.is_dir()
        name = raw[:-1] if directory else raw
        parts = name.split("/")
        base.require(len(parts) <= 5 and len(raw.encode()) <= 512 and
                     all(p not in ("", ".", "..") for p in parts) and
                     not any(ord(c) < 32 or c in "\\:" for c in raw), "ZIP 成员路径无效")
        mode = stat.S_IFMT(info.external_attr >> 16)
        base.require(mode in (0, stat.S_IFDIR if directory else stat.S_IFREG) and
                     not info.external_attr & 8 and not (info.external_attr & 16 and not directory) and
                     not info.flag_bits & (1 | 64) and
                     info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                     "ZIP 成员类型、加密或压缩方式不受支持")
        base.require(name not in seen and (not directory or info.file_size == 0), "ZIP 成员重复或目录无效")
        seen.add(name)
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            key = unicodedata.normalize("NFC", prefix).casefold()
            base.require(spellings.setdefault(key, prefix) == prefix, "ZIP 成员名称冲突")
            if i < len(parts) or directory:
                dirs.add(prefix)
        if not directory:
            files[name] = info
        total += info.file_size
        base.require(info.file_size <= max_item and total <= MAX_TOTAL, "ZIP 展开大小超限")
    base.require(not dirs.intersection(files), "ZIP 文件与目录冲突")
    return files, dirs


def entry_path(files):
    if "sample.json" in files:
        return "sample.json"
    candidates = [p for p in files if p.count("/") == 1 and p.endswith("/sample.json")]
    base.require(len(candidates) <= 1, "ZIP 含多个并列样本入口")
    base.require(len(candidates) == 1, GUIDANCE)
    return candidates[0]


def transfer(archive, stream, info, output, checkpoint, previous, *, max_item=MAX_ITEM):
    # ZipExtFile checks the local header/name and overlapping compressed ranges.
    # Count the actual decoder output: ZipExtFile.read clips it to the declared size.
    size = crc = 0
    decoder = zlib.decompressobj(-15) if info.compress_type == zipfile.ZIP_DEFLATED else None
    with archive.open(info):
        remaining = info.compress_size
        while remaining:
            checkpoint()
            block = stream.read(min(BLOCK, remaining))
            base.require(block, "ZIP 成员被截断")
            remaining -= len(block)
            while block:
                data = decoder.decompress(block, BLOCK) if decoder else block
                size += len(data)
                base.require(size <= min(max_item, info.file_size) and previous + size <= MAX_TOTAL,
                             "ZIP 实际展开大小超限")
                crc = zlib.crc32(data, crc)
                if output:
                    output.write(data)
                if not decoder:
                    break
                base.require(not decoder.unused_data, "ZIP 压缩数据长度不符")
                block = decoder.unconsumed_tail
    base.require((not decoder or decoder.eof) and size == info.file_size and crc == info.CRC,
                 "ZIP 成员长度或 CRC 不符")
    return size


def extract(stream, root, outfit, update, checkpoint):
    # Bound the central directory before ZipFile allocates its ZipInfo list.
    end = zipfile._EndRecData(stream)
    base.require(end and end[zipfile._ECD_ENTRIES_TOTAL] <= MAX_MEMBERS and
                 end[zipfile._ECD_SIZE] <= 64 << 10, "ZIP 目录无效或超限")
    with zipfile.ZipFile(stream) as archive:
        files, dirs = members(archive)
        entry = entry_path(files)
        prefix = entry[:-len("sample.json")]
        update(stage="extract", entry=entry)
        top = BytesIO()
        transfer(archive, stream, files[entry], top, checkpoint, 0)
        descriptor = json.loads(top.getvalue(), object_pairs_hook=base._json_object)
        schema = descriptor.get("schema") if isinstance(descriptor, dict) else None
        base.require(schema in (base.SCHEMA, work.SCHEMA, full.SCHEMA), GUIDANCE)
        base.require((schema == base.SCHEMA) == (outfit == "base"), "样本与选中的衣装不符")
        required = {entry}
        if schema == full.SCHEMA:
            expected = full.descriptor(full.source_rows())
            base.require(descriptor == expected, "工作装顶层样本声明与来源索引不符")
            required.update(prefix + p for p in expected["expressions"].values())
            required.add(prefix + expected["motion"])
        image_dir = prefix + ("motion/" if schema == full.SCHEMA else "") + "images/"
        images = {p for p in files if p.startswith(image_dir) and re.fullmatch("[a-f0-9]{64}\\.png", p[len(image_dir):])}
        required.update(images)
        parents = {str(d) for p in required for d in Path(p).parents if d != Path(".")}
        base.require(len(images) == (42 if schema == base.SCHEMA else 14) and
                     files.keys() == required and dirs == parents, "ZIP 成员与所选样本清单不符（缺件、额外文件或并列入口）")
        total = 0
        for info in archive.infolist():
            checkpoint()
            dest = root / info.filename
            if info.is_dir():
                transfer(archive, stream, info, None, checkpoint, total)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as output:
                    total += transfer(archive, stream, info, output, checkpoint, total)
    return root / entry


@contextmanager
def sample_input(path, outfit, update, checkpoint):
    if path.name == "sample.json":
        yield path
        return
    with tempfile.TemporaryDirectory(prefix="qg-", dir="/tmp") as directory:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path, flags), "rb") as stream:
            info = os.fstat(stream.fileno())
            base.require(stat.S_ISREG(info.st_mode) and info.st_size <= MAX_ZIP, "ZIP 类型或大小无效")
            digest = sha256()
            size = 0
            while block := stream.read(BLOCK):
                checkpoint()
                size += len(block)
                base.require(size <= MAX_ZIP, "ZIP 实际大小超限")
                digest.update(block)
            checkpoint()
            base.require(size == info.st_size, "读取期间 ZIP 大小已改变")
            update(zip_bytes=size, zip_sha256=digest.hexdigest())
            manifest = extract(stream, Path(directory), outfit, update, checkpoint)
        checkpoint()
        yield manifest
