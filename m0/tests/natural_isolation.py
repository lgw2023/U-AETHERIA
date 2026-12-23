"""Exercise a clean natural-chat installation with historical code physically absent."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]
EXCLUDED = (
    "fact_review.py", "sharing_review.py", "wording_review.py", "relation_review.py",
    "visit.py", "progress_event.py", "progress_dialogue.py", "shared_scene.py", "narrative.py",
    "legacy_reply.py", "legacy_reply.mjs", "attribution.mjs", "meaning.py", "turn_sources.py",
    "response_scope.py", "response_units.py", "expression.py", "utterance.py", "speech.json",
)


def run(dsh):
    assert not set(EXCLUDED).intersection(p.name for p in (ROOT / "aetheria_m0").iterdir())
    with TemporaryDirectory() as tmp:
        sandbox = Path(tmp).resolve()
        shutil.copytree(ROOT / "aetheria_m0", sandbox / "aetheria_m0",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "m0/tests", sandbox / "m0/tests",
                        ignore=shutil.ignore_patterns("__pycache__"))
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((".", "m0/tests")))
        for suite in ("natural_chat_integration", "memory_policy_integration"):
            subprocess.run([sys.executable, "-B", "-m", "m0.tests." + suite, str(dsh)],
                           cwd=sandbox, env=env, check=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(strict=True))
