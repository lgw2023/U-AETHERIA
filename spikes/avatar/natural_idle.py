"""Optional immutable base-outfit capability. Only the two lid images are installed."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import plistlib
import zipfile

from assets import member
from static_outfits import replace_file
from aetheria_m0.outfits import package

ARCHIVE = "a606bbaf42d378bd9546179675d0e15b7b5fd4fd03a1af2113242e1160fba019"
SPEC = dict(id="qiguang.c03.base.blink/1", source=ARCHIVE, neutral="E02",
            dependency=package("base")["digest"], codes=["B01", "B02", "B01"],
            durations_ms=[70, 80, 70], images={
                "B01": "1ee2831a2a46d0f4b9db04540bb55b5e0e03b8a5ad59464d999e7da1cd426df8",
                "B02": "356d15ccfad2ecbffa86642fa4764f7133e1d48c6ee5b794b11e12841088f320"})
NAME = "natural-idle-r01.plist"
RUNTIME_DIGEST = "4f24b5bd0dcca01a1d09d4dfe002d8f85b5772a61c64bcd8c64b4faa388c26a6"


def derive(archive):
    if sha256(archive).hexdigest() != ARCHIVE:
        raise ValueError("R03 ZIP 身份不匹配")
    with zipfile.ZipFile(BytesIO(archive)) as z:
        if sha256(z.read("session/review/E02.png")).hexdigest() != SPEC["dependency"]:
            raise ValueError("E02 身份不匹配")
        images = {k: z.read(f"session/review/blink-{k}.png") for k in SPEC["images"]}
    if any(sha256(v).hexdigest() != SPEC["images"][k] for k, v in images.items()):
        raise ValueError("眨眼帧身份不匹配")
    return plistlib.dumps(dict(spec=SPEC, images=images), fmt=plistlib.FMT_BINARY)


class NaturalIdlePackage:
    def __init__(self, packages):
        self.packages = packages
        self.directory = packages.directory(package("base"))
        self.path = self.directory / NAME

    def install(self, path):
        path = Path(path)
        if path.stat().st_size > 16567024:
            raise ValueError("自然待机包大小不匹配")
        with path.open("rb") as f:
            data = f.read(16567025)
        if path.suffix.lower() == ".zip":
            data = derive(data)
        if sha256(data).hexdigest() != RUNTIME_DIGEST:
            raise ValueError("自然待机包身份不匹配")
        with self.packages.install_lock("base"):
            replace_file(self.path, data)
        return self.status()

    def status(self):
        try:
            s = self.path.lstat()
            return f"{s.st_ino}:{s.st_size}:{s.st_mtime_ns}:{s.st_ctime_ns}"
        except OSError:
            return "missing"

    def read(self):
        with member(self.directory, NAME) as f:
            data = f.read(3000000)
        if sha256(data).hexdigest() != RUNTIME_DIGEST:
            raise ValueError("自然待机文件损坏，请用 R03 重新安装")
        return data
