import contextlib
import io
from pathlib import Path
import unittest


class ReadmeExampleTests(unittest.TestCase):
    @staticmethod
    def _example_code(readme, marker):
        section = readme.split(marker, 1)[1]
        start = section.index("```python")
        start = section.index("\n", start) + 1
        end = section.index("```", start)
        return section[start:end]

    def _run_example(self, marker):
        readme = Path(__file__).with_name("README.md").read_text(encoding="utf-8")
        code = self._example_code(readme, marker)
        namespace = {"__name__": "__readme_example__"}
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(compile(code, f"README.md#{marker}", "exec"), namespace)
        return namespace

    def test_readme_core_offline_example_runs(self):
        namespace = self._run_example("## 4. 核心用法（离线）")
        engine = namespace.get("engine")
        self.assertIsNotNone(engine)
        self.assertTrue(engine.closed)
        self.assertEqual(namespace.get("steps"), 4)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(namespace["sink"].pending_bytes(), 0)

    def test_readme_incremental_offline_example_runs(self):
        namespace = self._run_example("## 5. V02 增量文本流与停滞回收（离线）")
        engine = namespace.get("engine")
        self.assertIsNotNone(engine)
        self.assertTrue(engine.closed)
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(engine.turn_receipts[-1].segment_states, ("completed", "completed"))
        terminal_ids = [r.segment_id for r in engine.segment_receipts if r.terminal]
        self.assertEqual(terminal_ids, ["seg-0", "seg-1"])
        self.assertEqual(namespace["sink"].pending_bytes(), 0)

    def test_readme_v03_input_and_barge_in_example_runs(self):
        namespace = self._run_example(
            "## 6. V03 离线语音输入、流式 ASR 与可控打断（离线）"
        )
        pipeline = namespace["pipeline"]
        barge_pipeline = namespace["barge_pipeline"]
        engine = namespace["engine"]
        sink = namespace["sink"]
        self.assertTrue(pipeline.closed)
        self.assertTrue(barge_pipeline.closed)
        self.assertTrue(engine.closed)
        self.assertEqual(
            [(r.state, r.terminal, r.is_final, r.text) for r in namespace["results"]],
            [
                ("partial", False, False, "syn"),
                ("completed", True, True, "SYNTHETIC"),
            ],
        )
        self.assertEqual(
            namespace["results"], namespace["pre_end"] + namespace["collected"]
        )
        self.assertEqual(len(namespace["pre_end"]), 1)
        self.assertEqual(
            (namespace["pre_end"][0].state, namespace["pre_end"][0].is_final,
             namespace["pre_end"][0].end_sample),
            ("partial", False, None),
        )
        transport = namespace["transport"]
        self.assertIsNone(transport.request(1).end_sample)
        self.assertEqual(transport.end_audio_counts, ((1, 1),))
        self.assertEqual(
            transport.audio_bytes(1), namespace["vad_events"][-1].utterance.pcm
        )
        self.assertEqual(namespace["fed"], namespace["vad_events"])
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.turn_receipts[-1].state, "interrupted")
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")


if __name__ == "__main__":
    unittest.main()
