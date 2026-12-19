"""Prepare the optional, local arm64 encoder next to a standalone acceptance app."""
import argparse
from hashlib import file_digest
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED


def build(packages, model, destination):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from aetheria_m0.memory_embedding import ARM64_SHA256, MODEL, VOCAB_SHA256, checked
    checked(model / "tokenizer.json", VOCAB_SHA256)
    checked(model / "model_quantized.onnx", MODEL)
    destination.mkdir(mode=0o700)
    archive = destination / "arm64.zip"
    with ZipFile(archive, "x") as out:
        for name in ("numpy", "onnxruntime", "tokenizers"):
            for file in sorted((packages / name).rglob("*")):
                rel = file.relative_to(packages)
                if not file.is_file() or file.suffix not in (".py", ".so", ".dylib"):
                    continue
                if set(rel.parts) & {"tests", "test", "examples", "tools", "transformers", "quantization"}:
                    continue
                if file.name.startswith("libonnxruntime."):
                    continue  # The Python extension links its own CPU provider.
                out.writestr(ZipInfo(rel.as_posix()), file.read_bytes(), compress_type=ZIP_DEFLATED)
            for file in sorted(packages.glob(f"{name}-*.dist-info/**/LICENSE*")):
                if file.is_file():
                    out.writestr(ZipInfo(file.relative_to(packages).as_posix()), file.read_bytes())
    for name in ("tokenizer.json", "model_quantized.onnx"):
        shutil.copyfile(model / name, destination / name)
    with archive.open("rb") as f:
        if file_digest(f, "sha256").hexdigest() != ARM64_SHA256:
            raise ValueError("unrecognized arm64 package set")
    print("Verified offline encoder", archive.stat().st_size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("packages", "model", "destination"):
        parser.add_argument(name, type=Path)
    build(**vars(parser.parse_args()))
