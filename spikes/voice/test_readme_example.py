import contextlib
import io
from pathlib import Path
import unittest


class ReadmeExampleTests(unittest.TestCase):
    def test_readme_core_offline_example_runs(self):
        readme = Path(__file__).with_name("README.md").read_text(encoding="utf-8")
        marker = "## 4. 核心用法（离线）"
        self.assertIn(marker, readme)
        section = readme.split(marker, 1)[1]
        start = section.index("```python")
        start = section.index("\n", start) + 1
        end = section.index("```", start)
        code = section[start:end]
        namespace = {"__name__": "__readme_example__"}
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(compile(code, "README.md#core-example", "exec"), namespace)
        engine = namespace.get("engine")
        self.assertIsNotNone(engine)
        self.assertTrue(engine.closed)
        self.assertEqual(namespace.get("steps"), 4)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(namespace["sink"].pending_bytes(), 0)


if __name__ == "__main__":
    unittest.main()
