#!/usr/bin/env python3
"""Verify the exact Issue #36 attachments and inventory them outside the checkout."""

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import stat
import unicodedata
from zipfile import ZipFile


ZIP = (48_224_120, "5a53e35324a8e2c42680bbffaaaf31c788cd22622e0f20bffb69e0188fb0c266")
GIF = (600_172, "391f37c9408c435b2a3d65f306bf98e477b5893c1c36c7044a6c832b5b87862a")
ARCHIVES = {".zip", ".7z", ".rar", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".dmg"}
ARCHIVE_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06", b"7z\xbc\xaf\x27\x1c", b"Rar!", b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00")
EXECUTABLE_SIGNATURES = (b"#!", b"\x7fELF", b"MZ", b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def verify(path, expected):
    actual = (path.stat().st_size, digest(path))
    if actual != expected:
        raise ValueError(f"Attachment size or digest mismatch: {path.name}: {actual}")
    return {"size": actual[0], "sha256": actual[1]}


def validate_directory(archive):
    names, canonical = {}, {}
    for entry in archive.infolist():
        name = entry.orig_filename
        path = name.rstrip("/")
        parts = path.split("/")
        if any(part in {"", ".", ".."} or part.startswith(".") for part in parts) or any(
            char in "\\:" or ord(char) < 32 for char in path
        ) or entry.filename != name:
            raise ValueError(f"Unsafe or hidden ZIP path: {name!r}")
        if path in names:
            raise ValueError(f"Duplicate ZIP path: {name!r}")
        names[path] = entry.is_dir()
        for depth in range(1, len(parts) + 1):
            prefix = "/".join(parts[:depth])
            key = unicodedata.normalize("NFC", prefix).casefold()
            if canonical.setdefault(key, prefix) != prefix:
                raise ValueError(f"Case/NFC ZIP path collision: {prefix!r}")
        mode = entry.external_attr >> 16
        types = {0, stat.S_IFDIR} if entry.is_dir() else {0, stat.S_IFREG}
        if stat.S_IFMT(mode) not in types or (not entry.is_dir() and mode & 0o111):
            raise ValueError(f"Special or executable ZIP entry: {name!r} ({mode:o})")
        if entry.flag_bits & 1 or Path(path).suffix.lower() in ARCHIVES:
            raise ValueError(f"Encrypted entry or nested archive: {name!r}")
        if entry.file_size > 32 * 1024 * 1024 or entry.file_size > 100 * max(entry.compress_size, 1):
            raise ValueError(f"Excessive entry size or compression ratio: {name!r}")
    for path in names:
        for parent in Path(path).parents:
            if names.get(parent.as_posix()) is False:
                raise ValueError(f"ZIP directory also used as file: {parent}")
    if sum(entry.file_size for entry in archive.infolist()) > 256 * 1024 * 1024:
        raise ValueError("Excessive unpacked archive size")
    corrupt = archive.testzip()
    if corrupt is not None:
        raise ValueError(f"Failed ZIP CRC: {corrupt!r}")
    for entry in archive.infolist():
        if entry.is_dir():
            continue
        with archive.open(entry) as stream:
            header = stream.read(512)
        if header.startswith(ARCHIVE_SIGNATURES + EXECUTABLE_SIGNATURES) or header[257:262] == b"ustar":
            raise ValueError(f"Archive or executable signature: {entry.filename!r}")


def extract(archive, output):
    output.mkdir(mode=0o700, exist_ok=False)
    files = []
    for entry in archive.infolist():
        if entry.is_dir():
            continue
        target = output / entry.filename
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(entry) as source, target.open("xb") as destination:
            shutil.copyfileobj(source, destination)
        files.append({
            "path": entry.filename,
            "size": target.stat().st_size,
            "compressed_size": entry.compress_size,
            "crc32": f"{entry.CRC:08x}",
            "sha256": digest(target),
        })
    return files


def verify_inventory(result, root, report_path):
    report = json.loads(report_path.read_text(encoding="utf-8"))
    entries = report["records"] + report["unlisted_entries"]
    expected = {row["path"]: row for row in entries}
    actual = {row["path"]: row for row in result["files"]}
    if len(expected) != len(entries) or expected.keys() != actual.keys():
        raise ValueError("Audit JSON does not cover each archive file exactly once")
    for name, row in actual.items():
        if any(expected[name][field] != value for field, value in row.items()):
            raise ValueError(f"Audit JSON binary inventory mismatch: {name}")
    for variant in ("zip", "gif"):
        evidence = report["archive" if variant == "zip" else variant]
        if any(evidence[field] != value for field, value in result[variant].items()):
            raise ValueError(f"Audit JSON attachment mismatch: {variant}")
    manifest_root = report["archive"]["root"]
    manifest = json.loads((root / manifest_root / report["manifest"]["path"]).read_text(encoding="utf-8"))
    manifest_paths = set()
    for row in manifest["records"]:
        name = f"{manifest_root}/{row['path']}"
        if name in manifest_paths or name not in actual:
            raise ValueError(f"Duplicate or missing manifest file: {name}")
        if row["sha256"] != actual[name]["sha256"] or ("bytes" in row and row["bytes"] != actual[name]["size"]):
            raise ValueError(f"Manifest hash or size mismatch: {name}")
        manifest_paths.add(name)
    if manifest_paths != {row["path"] for row in report["records"]}:
        raise ValueError("Audit JSON records differ from the asset manifest")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    parser.add_argument("gif", type=Path)
    parser.add_argument("output", type=Path, help="New extraction directory outside this checkout")
    parser.add_argument("--audit", type=Path, help="Verify inventory against the committed audit JSON")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    for path in (args.zip, args.gif, args.output):
        if path.resolve().is_relative_to(root):
            parser.error("attachments and extraction directory must be outside the checkout")
    os.umask(0o077)
    result = {"zip": verify(args.zip, ZIP), "gif": verify(args.gif, GIF)}
    with ZipFile(args.zip) as archive:
        validate_directory(archive)
        result["directories"] = sum(entry.is_dir() for entry in archive.infolist())
        result["files"] = extract(archive, args.output)
    if args.audit:
        verify_inventory(result, args.output, args.audit)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
