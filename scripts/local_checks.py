"""Run Avatar Studio checkout checks and retain evidence for the current commit."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import mkdtemp


ROOT = Path(__file__).resolve().parents[1]


def checkout():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()
    return dict(head=git("rev-parse", "HEAD"), dirty=bool(git("status", "--porcelain")))


def fixture_builds(out, python, env):
    results = {}
    for fixture in ("wide", "tall"):
        recipe = ROOT / f"fixtures/{fixture}/recipe.json"
        subprocess.run([python, "-m", "studio", "validate", str(recipe)], cwd=ROOT, env=env, check=True)
        builds = []
        for repeat in (1, 2):
            dest = out / f"{fixture}-{repeat}"
            subprocess.run([python, "-m", "studio", "compile", str(recipe), "--out", str(dest)],
                           cwd=ROOT, env=env, check=True)
            current = (dest / "current").resolve()
            builds.append({str(path.relative_to(current)): sha256(path.read_bytes()).hexdigest()
                           for path in current.rglob("*") if path.is_file()})
        if builds[0] != builds[1]:
            raise ValueError(f"non-deterministic package: {fixture}")
        report = json.loads((out / f"{fixture}-1/current/report.json").read_bytes())
        if any(report["comparison"].values()):
            raise ValueError(f"neutral differs: {fixture}")
        results[fixture] = dict(files=len(builds[0]), same_hashes=True, manifest=builds[0]["manifest.json"],
                                neutral=report["comparison"])
    (out / "fixture-comparisons.json").write_text(json.dumps(results, indent=2) + "\n")


def browser_checks(out, args, env, results):
    with (out / "studio-server.log").open("w") as server_log:
        server = subprocess.Popen([sys.executable, "-m", "studio", "serve", "--port", "0"],
                                  cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=server_log, text=True)
        try:
            first = server.stdout.readline().strip()
            server_log.write(first + "\n")
            server_log.flush()
            if not first.startswith("Workshop http://127.0.0.1:"):
                raise ValueError("the Studio loopback server did not start")
            address = first.split()[1].rstrip("/")
            for label, script, url_flag in (("workshop", "tests/workshop.py", "--url"),
                                            ("webgl2", "adapters/webgl2/verify.py", "--base")):
                destination = out / label
                with (out / f"{label}.log").open("w") as log:
                    results[label] = subprocess.run([args.browser_python, script, url_flag, address,
                                                      "--output", str(destination)],
                                                     cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
        finally:
            server.terminate()
            server.wait(timeout=10)
            server.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-parent", type=Path, default=ROOT / "evidence")
    parser.add_argument("--browser-python", default=sys.executable,
                        help="Python with Playwright as well as the Studio requirements")
    parser.add_argument("--node", default="node")
    parser.add_argument("--cpu-only", action="store_true")
    args = parser.parse_args()
    args.output_parent.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(prefix="r03-checks-", dir=args.output_parent.resolve()))
    temp = output / "tmp"
    temp.mkdir()
    env = dict(os.environ, TMPDIR=str(temp), PYTHONDONTWRITEBYTECODE="1")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT), env.get("PYTHONPATH"))))
    start = checkout()
    started = datetime.now(timezone.utc).isoformat()
    print(output, flush=True)
    results = {}
    with (output / "unit.log").open("w") as log:
        results["unit"] = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
                                         cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
    with (output / "javascript.tap").open("w") as log:
        tests = sorted((ROOT / "tests").glob("*.test.mjs"))
        try:
            results["javascript"] = subprocess.run(
                [args.node, "--test", "--test-reporter=tap", *tests], cwd=ROOT, env=env,
                stdout=log, stderr=subprocess.STDOUT).returncode
        except OSError as error:
            log.write(str(error) + "\n")
            results["javascript"] = 1
    try:
        fixture_builds(output, sys.executable, env)
        results["determinism"] = 0
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        (output / "fixture-error.txt").write_text(str(error))
        results["determinism"] = 1
    if not args.cpu_only:
        try:
            browser_checks(output, args, env, results)
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            (output / "browser-error.txt").write_text(str(error))
            results["browser_setup"] = 1
    finish = checkout()
    summary = dict(checkout=start, final_checkout=finish, clean_commit=start == finish and not start["dirty"],
                   platform=platform.platform(), python=platform.python_version(), results=results,
                   started_at=started, ended_at=datetime.now(timezone.utc).isoformat())
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(results, flush=True)
    return int(any(results.values()) or start != finish)


if __name__ == "__main__":
    sys.exit(main())
