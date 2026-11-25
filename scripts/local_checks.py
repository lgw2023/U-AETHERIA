#!/usr/bin/env python3
"""Run project checks against the current Git checkout and retain local evidence."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from datetime import datetime, timezone

SUITES = ("contracts", "synthetic", "art-preview", "native-workshop")
SCRIPTS = Path(__file__).resolve().parent / "checks"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def checkout():
    return {
        "head": git("rev-parse", "HEAD"),
        "dirty": bool(git("status", "--porcelain", "--untracked-files=normal")),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suites", nargs="*", metavar="SUITE", help=", ".join(SUITES) + " (default: all)")
    parser.add_argument("--output-parent", type=Path, default=Path(tempfile.gettempdir()))
    args = parser.parse_args()
    suites = args.suites or SUITES
    if any(s not in SUITES for s in suites):
        parser.error("available suites: " + ", ".join(SUITES))

    root = Path(git("rev-parse", "--show-toplevel")).resolve()
    os.chdir(root)
    parent = args.output_parent.expanduser().resolve()
    if parent.is_relative_to(root):
        parser.error("choose an evidence directory outside the checkout")
    parent.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="u-aetheria-checks-", dir=parent))
    start = checkout()
    env = dict(os.environ, CHECK_OUTPUT=str(output), APPEARANCE_HEAD_SHA=start["head"],
               PYTHONDONTWRITEBYTECODE="1")
    # Keep child processes on the same Python environment as this entry point.
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    # Avoid inherited interpreter flags disabling assertions in the native fixtures.
    env.pop("PYTHONOPTIMIZE", None)
    report = {
        "checkout": start,
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "started_at": datetime.now(timezone.utc).isoformat(),
        "suites": list(dict.fromkeys(suites)),
        "results": {},
        "script_sha256": {},
    }
    print(f"Local evidence: {output}", flush=True)
    for suite in report["suites"]:
        script = SCRIPTS / f"{suite}.sh"
        report["script_sha256"][suite] = hashlib.sha256(script.read_bytes()).hexdigest()
        log = output / f"{suite}.log"
        print(f"Running {suite} → {log}", flush=True)
        with log.open("w") as stream:
            status = subprocess.run(["sh", str(script)],
                                    stdout=stream, stderr=subprocess.STDOUT, env=env).returncode
        report["results"][suite] = status
        print(f"{suite}: exit {status}", flush=True)
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    end = checkout()
    report["final_checkout"] = end
    report["clean_commit"] = start == end and not start["dirty"]
    (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    return int(any(report["results"].values()) or end != start)


if __name__ == "__main__":
    sys.exit(main())
