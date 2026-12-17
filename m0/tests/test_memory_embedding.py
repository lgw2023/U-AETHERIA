import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from aetheria_m0.memory_embedding import Encoder, checked


class Embedding(unittest.TestCase):
    def test_integrity_before_load(self):
        with TemporaryDirectory() as root:
            f = Path(root) / "tokenizer.json"
            with self.assertRaises(FileNotFoundError):
                Encoder(root)
            f.write_bytes(b"error")
            with self.assertRaisesRegex(ValueError, "model_integrity"):
                Encoder(root)
            with self.assertRaises(ValueError):
                checked(f, "0" * 64)

    @unittest.skipUnless(os.getenv("AETHERIA_MEMORY_ONNX_DIR"), "opt-in local weights")
    def test_offline_cpu_segments(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            encoder = Encoder(os.environ["AETHERIA_MEMORY_ONNX_DIR"])
            import numpy as np

            self.assertEqual(encoder.net.get_providers(), ["CPUExecutionProvider"])
            text = "琴" * 1024 + "并未归还"
            for query in (False, True):
                pieces = list(encoder.segments(text, query))
                self.assertGreater(len(pieces), 2)
                self.assertEqual("".join(text[a:b] for (a, b), _ in pieces), text)
                vector = encoder.embed(text, query)
                self.assertEqual(vector.shape, (512,))
                self.assertAlmostEqual(float(np.linalg.norm(vector)), 1.0, places=5)
                self.assertFalse(np.array_equal(vector, pieces[0][1]))
