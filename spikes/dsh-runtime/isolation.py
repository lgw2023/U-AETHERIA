"""Synthetic per-process homes, workspace and environment allowlist."""
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def isolated_env(root):
    for name in ("user", "agents", "dsh", "workspace", "tmp", "config", "cache", "data", "state"):
        (root / name).mkdir(mode=0o700, parents=True, exist_ok=True)
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": str(root / "user"),
        "DSH_HOME": str(root / "dsh"),
        "DSH_AGENTS_HOME": str(root / "agents"),
        "TMPDIR": str(root / "tmp"),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_CACHE_HOME": str(root / "cache"),
        "XDG_DATA_HOME": str(root / "data"),
        "XDG_STATE_HOME": str(root / "state"),
        "DSH_TELEMETRY_DISABLED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def launch_fixture(root, profile, model=True):
    env = isolated_env(root)
    manifests = Path(env["DSH_HOME"]) / "profiles"
    manifests.mkdir(exist_ok=True)
    (manifests / f"{profile}.json").write_text(json.dumps({
        profile + "-ready": "available",
        profile + "-blocked": "unapproved",
        profile + "-staged": "saved",
        profile + "-broken": "load_failed",
    }))
    if model:
        env["SPIKE_MODEL_KEY"] = "synthetic-" + profile
    return subprocess.Popen(
        [sys.executable, str(HERE / "fixture.py"), "--profile", profile], env=env,
        cwd=root / "workspace", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
