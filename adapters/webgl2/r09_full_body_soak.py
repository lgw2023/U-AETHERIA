"""Run both R09 full-body packages continuously and record browser submissions."""
import argparse
from pathlib import Path
import re
import subprocess
from threading import Thread
from time import monotonic

from r05_live import DEFAULT_CHROME, HERE, save, sync_playwright
from r05_soak import statistics, timestamp
from r09_full_body import server_for


def gpu_sample():
    result = subprocess.run(["ioreg", "-r", "-c", "AGXAccelerator", "-l", "-d", "1"],
                            capture_output=True, text=True, check=True)
    block = re.search(r'"PerformanceStatistics" = \{([^}]*)', result.stdout)
    keys = ("Device Utilization %", "Renderer Utilization %", "Tiler Utilization %",
            "Alloc system memory", "In use system memory", "recoveryCount")
    return {key: int(value) for key, value in re.findall(r'"([^"]+)"=(\d+)', block[1]) if key in keys} if block else {}


def percentile(buckets, fraction):
    count = sum(bucket[1] for bucket in buckets)
    for value, frequency in buckets:
        fraction -= frequency / count
        if fraction <= 1e-12:
            return value
    return buckets[-1][0] if buckets else None


def monitor(browser, page, evidence, seconds):
    cdp = browser.new_browser_cdp_session()
    page.wait_for_function("() => window.avatarStudio?.snapshot().packet?.movement[2] === 'Idle'")
    page.evaluate((HERE / "r09-full-body-soak.mjs").read_text())
    start, at = monotonic(), timestamp()
    samples = []
    evidence_meta = dict(start=at, target_s=seconds, displayedOnPhysicalScreen=False,
                         visibilitySource="simulated Page Visibility events in headless Chromium",
                         gpuScope="system-wide AGXAccelerator plus per-process Chromium GPU CPU and RSS")
    graphics = cdp.send("SystemInfo.getInfo")["gpu"]
    evidence_meta["graphics"] = {key: graphics["auxAttributes"].get(key)
                                 for key in ("glRenderer", "glVendor", "glVersion")}
    while True:
        report = page.evaluate("window.readLongRunning()")
        assert not report["error"], report["error"]
        rows = {key: report[key] for key in ("counts", "elapsedMs", "heapBytes", "state")}
        samples.append(dict(at=timestamp(), browser=rows, processes=statistics(cdp), gpu=gpu_sample()))
        remaining = seconds - (monotonic() - start)
        save(evidence, dict(evidence_meta, samples=samples))
        if remaining <= 0:
            break
        page.wait_for_timeout(min(30, remaining) * 1000)
    final = page.evaluate("window.endLongRunning()")
    end, elapsed = timestamp(), monotonic() - start
    final["percentilesMs"] = {key: {label: percentile(buckets, p) for label, p in
                              (("p50", .5), ("p95", .95), ("p99", .99), ("max", 1))}
                              for key, buckets in final["histogramMs"].items()}
    browser.close()
    pids = {process["pid"] for sample in samples for process in sample["processes"]}
    remaining = subprocess.run(["ps", "-o", "pid=", "-p", ",".join(map(str, pids))],
                               capture_output=True, text=True).stdout.split()
    save(evidence, dict(evidence_meta, end=end, elapsed_s=elapsed, samples=samples,
                        final=final, browser_pids_remaining=remaining))
    assert elapsed >= seconds and final["elapsedMs"] >= seconds * 1000 and not final["error"]
    assert all(final["counts"][key] > 0 for key in ("left", "right", "switches", "stale"))
    assert not remaining and all(not any(counts.values()) for counts in final["released"].values())
    if seconds >= 1800:
        for event in ("paused", "resume", "hide", "show", "stopped", "play", "reverse"):
            assert sum(item["name"] == event for item in final["events"]) >= 2, event


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("materials", "s04", "s05", "evidence"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--seconds", type=int, default=1800)
    args = parser.parse_args()
    if args.seconds < 5 or args.evidence.exists():
        parser.error("Use a new evidence file and at least five seconds")
    with server_for(args.materials, {"left": args.s04, "right": args.s05}) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=DEFAULT_CHROME,
                    args=["--disable-background-networking", "--use-angle=metal", "--enable-precise-memory-info"])
                try:
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_port}/live")
                    monitor(browser, page, args.evidence, args.seconds)
                finally:
                    if browser.is_connected():
                        browser.close()
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
