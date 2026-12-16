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


if __name__ == "__main__":
    unittest.main()
