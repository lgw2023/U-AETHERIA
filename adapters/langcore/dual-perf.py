# SPDX-License-Identifier: AGPL-3.0-only
"""Measure the frozen two-pass path in browser-paced and R01 readback modes."""
import argparse
from pathlib import Path
import sys
import threading
import time

import numpy as np
import psutil
from playwright.sync_api import sync_playwright

from verify import HERE, browser, save


def process_stats(main, started):
    by_role = {}
    for process in [main, *main.children(recursive=True)]:
        try:
            command = process.cmdline()
            kind = next((arg.split("=")[1] for arg in command if arg.startswith("--type=")), "browser")
            if kind not in ("browser", "renderer", "gpu-process"):
                continue
            cpu = process.cpu_times()
            by_role.setdefault(kind, []).append(dict(pid=process.pid, cpu_seconds=cpu.user + cpu.system,
                                                      rss_mib=process.memory_info().rss / 2**20))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return dict(seconds=time.monotonic() - started, roles=by_role)


def compare_modes(args, bench):
    observations = {}
    for mode in ("async", "readback"):
        with sync_playwright() as pw:
            worker, _, page, blocked = browser(pw, port=args.port)
            main = next(p for p in psutil.Process().children(recursive=True) if p.name() == "Google Chrome")
            page.evaluate("spike.load('C03')")
            page.add_script_tag(path=HERE / "filter-probe.js")
            page.evaluate("filterProbe.setup('dual',372,496)")
            targets = [bench.targets(i, "combined") for i in range(args.frames)]
            for i in range(6):
                page.evaluate("p=>filterProbe.frame(p,1/30,false,false)", targets[i % len(targets)])
            started = time.monotonic()
            samples = [process_stats(main, started)]
            done = threading.Event()

            def collect():
                while not done.wait(.25):
                    samples.append(process_stats(main, started))

            sampler = threading.Thread(target=collect)
            sampler.start()
            collected = []
            try:
                if mode == "async":
                    collected = page.evaluate("""targets => new Promise(resolve => {
                      const data = [];
                      const start = performance.now();
                      function next(now) {
                        if (now < start + data.length * 1000 / 30) {
                          requestAnimationFrame(next);
                          return;
                        }
                        const submit = filterProbe.frame(targets[data.length],1/30,false,false,false);
                        data.push([now-start,submit]);
                        if (data.length < targets.length) requestAnimationFrame(next);
                        else resolve(data);
                      }
                      requestAnimationFrame(next);
                    })""", targets)
                else:
                    for index, target in enumerate(targets):
                        time.sleep(max(0, started + index / 30 - time.monotonic()))
                        stamp = (time.monotonic() - started) * 1000
                        submit = page.evaluate("p=>filterProbe.frame(p,1/30,false,false)", target)
                        collected.append([stamp, submit])
            finally:
                done.set()
                sampler.join()
            samples.append(process_stats(main, started))
            elapsed = time.monotonic() - started
            captures = page.evaluate("filterProbe.counts()")
            assert captures["uploads"] == args.frames + 6 and not blocked
            page.evaluate("filterProbe.stop();spike.dispose()")
            reports = {}
            for role in ("browser", "renderer", "gpu-process"):
                series = [dict(seconds=s["seconds"], pids=sorted(p["pid"] for p in s["roles"][role]),
                               cpu_seconds=sum(p["cpu_seconds"] for p in s["roles"][role]),
                               rss_mib=sum(p["rss_mib"] for p in s["roles"][role]))
                          for s in samples if role in s["roles"]]
                cpu = [100 * (b["cpu_seconds"] - a["cpu_seconds"]) / (b["seconds"] - a["seconds"])
                       for a, b in zip(series, series[1:]) if a["pids"] == b["pids"]]
                reports[role] = dict(cpu_percent_median=float(np.median(cpu)) if cpu else None, samples=series)
            submissions = [entry[1] for entry in collected]
            observations[mode] = dict(elapsed_seconds=elapsed, frames=len(collected), counts=captures,
                                      achieved_hz=(len(collected) - 1) * 1000 / (collected[-1][0] - collected[0][0]),
                                      p50_ms=float(np.percentile(submissions, 50)),
                                      p95_ms=float(np.percentile(submissions, 95)), processes=reports)
            worker.close()
    args.output.mkdir(parents=True, exist_ok=True)
    save(args.output, "dual-performance.json", observations)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spike", type=Path)
    parser.add_argument("--port", type=int, default=18961)
    parser.add_argument("--frames", type=int, default=120)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.spike / "tests"))
    import bench
    compare_modes(args, bench)
