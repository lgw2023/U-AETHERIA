"""Local Xenova/bge-small-zh-v1.5 (75c43b069aac4d136ba6bc1122f995fedcfd2781).

No hub, download, custom op, model path passed to ORT, or persistent query cache.
"""

from functools import lru_cache
from . import recall_timing
from hashlib import sha256
from pathlib import Path

MODEL = "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc"
VOCAB_SHA256 = "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"
INSTRUCTION = "为这个句子生成表示以用于检索相关文章："
DIM = 512


def checked(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError("model_integrity")
    return raw


# CPython 3.12 arm64. Never add the user-supplied model folder to sys.path.
# The slim app may use one pinned offline dependency archive, installed
# alongside the two separately pinned model files.
ARM64_SHA256 = "20c6b4bdb33e76c2c1d73813e7e16fefd0d970c4e1a77269bfd1da7ed601d626"
ARM64_SIZE = 18134955


@lru_cache(maxsize=1)
def load_native_packages(archive):
    from io import BytesIO
    import sys
    from tempfile import TemporaryDirectory
    from zipfile import ZipFile

    if archive.stat().st_size != ARM64_SIZE or archive.is_symlink():
        raise ValueError("encoder_package")
    with archive.open("rb") as stream:
        data = stream.read(ARM64_SIZE + 1)
    if sha256(data).hexdigest() != ARM64_SHA256:
        raise ValueError("encoder_integrity")
    # Extract exactly the bytes just verified into a fresh private directory.
    # Keep the directory alive for lazy imports until Core exits.
    folder = TemporaryDirectory(prefix="ua-encoder-")
    with ZipFile(BytesIO(data)) as z:
        z.extractall(folder.name)
    sys.path.append(folder.name)
    return folder


class Encoder:
    @recall_timing.measured("encoder_start")
    def __init__(self, root):
        root = Path(root)
        tokenizer = checked(root / "tokenizer.json", VOCAB_SHA256)
        model = checked(root / "model_quantized.onnx", MODEL)
        if (root / "arm64.zip").is_file():
            load_native_packages(root / "arm64.zip")
        import onnxruntime as ort
        from tokenizers import Tokenizer

        ort.disable_telemetry_events()
        self.tokenizer = Tokenizer.from_str(tokenizer.decode())
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.net = ort.InferenceSession(model, options, providers=["CPUExecutionProvider"])
        if self.net.get_providers() != ["CPUExecutionProvider"]:
            raise ValueError("provider")

    def segments(self, text, query=False):
        """Token spans belong to a single source. No segment is independently citable."""
        import numpy as np

        prefix = self.tokenizer.encode(INSTRUCTION, add_special_tokens=False).ids if query else []
        encoded = self.tokenizer.encode(text, add_special_tokens=False)
        ids, offsets = encoded.ids, encoded.offsets
        if not ids:
            raise ValueError("empty_input")
        limit = 510 - len(prefix)
        for start in range(0, len(ids), limit):
            end = min(start + limit, len(ids))
            tokens = [
                self.tokenizer.token_to_id("[CLS]"),
                *prefix,
                *ids[start:end],
                self.tokenizer.token_to_id("[SEP]"),
            ]
            words = np.asarray([tokens], dtype=np.int64)
            fields = dict(
                input_ids=words, attention_mask=np.ones_like(words), token_type_ids=np.zeros_like(words)
            )
            vector = self.net.run(None, {i.name: fields[i.name] for i in self.net.get_inputs()})[0][0, 0]
            norm = np.linalg.norm(vector)
            if vector.shape != (DIM,) or not np.isfinite(norm) or norm <= 0:
                raise ValueError("invalid_vector")
            yield (offsets[start][0], offsets[end - 1][1]), vector / norm

    @recall_timing.measured("onnx")
    def embed(self, text, query=False):
        import numpy as np

        vectors = [v for _, v in self.segments(text, query)]
        if len(vectors) == 1:
            return vectors[0]
        vector = np.mean(vectors, axis=0)
        norm = np.linalg.norm(vector)
        if not np.isfinite(norm) or norm <= 0:
            raise ValueError("invalid_pool")
        return vector / norm
