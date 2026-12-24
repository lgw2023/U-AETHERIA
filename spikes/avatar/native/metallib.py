"""Compile one self-contained Metal source at a time with stable input names."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile


@lru_cache(maxsize=16)
def compile_library(name, source):
    # No developer paths, timestamps, incremental state or other build products
    # enter the inputs. Audit uses this with checkout bytes, never bundle bytes.
    with tempfile.TemporaryDirectory() as work:
        folder = Path(work)
        (folder/name).write_bytes(source)
        xcrun = ["xcrun", "-sdk", "macosx"]
        subprocess.run([*xcrun, "metal", "-mmacosx-version-min=14.0", "-c", name, "-o", "shader.air"],
                       cwd=folder, check=True)
        subprocess.run([*xcrun, "metallib", "shader.air", "-o", "shader.metallib"], cwd=folder, check=True)
        return (folder/"shader.metallib").read_bytes()


def build(folder, names):
    pins = {}
    for name in names:
        data = compile_library(name, (folder/name).read_bytes())
        library = name+"lib"
        (folder/library).write_bytes(data)
        pins[library] = sha256(data).hexdigest()
    if names == ["Audit.metal"]:
        print(pins["Audit.metallib"])
    else:
        # Embed the trusted digests in the host, independent of build.json.
        print("let shaderPins = [")
        for name, digest in sorted(pins.items()):
            print(f'    "{name}": "{digest}",')
        print("]")


if __name__ == "__main__":
    build(Path(sys.argv[1]), sys.argv[2:])
