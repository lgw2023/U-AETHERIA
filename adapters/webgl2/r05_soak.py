"""Measure local S05 WebGL2 residency with repeated real LOCO walk episodes."""
import argparse
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path
import subprocess
from threading import Thread
from time import monotonic

from r05_live import DEFAULT_CHROME, PlanSession, load_profile, save, server_for, sync_playwright

DRAW = """async ({rows}) => {
  const {loadLiveRenderer} = await import('/package/legs/r05-live.mjs');
  const source = document.createElement('canvas');
  const live = await loadLiveRenderer(source, '/package/legs/');
  const views = [[186, 248], [372, 496]].map(([w, h]) => {
    const canvas = document.createElement('canvas');
    [canvas.width, canvas.height] = [w, h];
    document.body.append(canvas);
    return canvas.getContext('2d');
  });
  const start = performance.now();
  let ticks = 0, drawn = 0, error = null, prior = -1, raf;
  const times = {mask:0, patch:0, pose:0, submit:0};
  function tick(now) {
    const index = Math.floor((now - start) * .06);
    const episode = Math.floor(index / rows.length);
    const row = rows[index % rows.length];
    if (row && index !== prior) {
      const packet = {...row, time: index/60, generation: episode * 8 + row.generation};
      try {
        const result = live.draw(packet, packet.generation);
        if (result.status !== 'ok') throw Error(result.status);
        times.mask += result.maskMs;
        times.patch += result.maskAndPatchMs - result.maskMs;
        times.pose += result.poseMs;
        times.submit += result.drawMs;
        if (live.adapter.report.presents !== drawn) {
          drawn = live.adapter.report.presents;
          for (const view of views) {
            const {width, height} = view.canvas;
            view.clearRect(0, 0, width, height);
            view.drawImage(source, 0, 0, width, height);
          }
        }
        ticks++;
        prior = index;
      } catch (cause) { error = cause.message; }
    }
    if (!error) raf = requestAnimationFrame(tick);
  }
  raf = requestAnimationFrame(tick);
  window.readSoak = () => ({ticks, drawn, error, times, elapsedMs:performance.now()-start,
    report:{...live.adapter.report}, heap: performance.memory?.usedJSHeapSize});
  window.endSoak = () => {
    cancelAnimationFrame(raf);
    const report = window.readSoak();
    live.adapter.dispose();
    return {...report, released:live.adapter.ownership()};
  };
}"""


def statistics(cdp):
    records = cdp.send("SystemInfo.getProcessInfo")["processInfo"]
    pids = [str(process["id"]) for process in records]
    listing = subprocess.run(["ps", "-o", "pid=,rss=", "-p", ",".join(pids)],
                             capture_output=True, text=True, check=True)
    rss = dict(line.split() for line in listing.stdout.splitlines())
    return [dict(pid=p["id"], kind=p["type"], cpu_s=p["cpuTime"], rss_kib=int(rss.get(str(p["id"]), -1)))
            for p in records]


def timestamp():
    return datetime.now(timezone.utc).astimezone().isoformat()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("package", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--seconds", type=int, default=1800)
    args = parser.parse_args()
    candidate, rig, _, _ = load_profile("s05", args.materials)
    time = F(0)
    session = PlanSession(rig.spec, candidate, lambda: time)
    rows = []
    actions = {0: "play", 100: "high", 175: "pause", 210: "resume", 335: "stop"}
    for i in range(540):
        time = F(i, 60)
        rows.append(session.sample(actions.get(i)))
    assert rows[-1]["movement"][2] == "Idle"
    with server_for(args.package, session) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=DEFAULT_CHROME,
                    args=["--disable-background-networking", "--use-angle=metal", "--enable-precise-memory-info"])
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/catalog")
                cdp = browser.new_browser_cdp_session()
                page.evaluate(DRAW, dict(rows=rows))
                start, at = monotonic(), timestamp()
                samples = []
                while True:
                    remaining = args.seconds - (monotonic() - start)
                    if remaining <= 0:
                        break
                    page.wait_for_timeout(min(60, remaining) * 1000)
                    report = page.evaluate("window.readSoak()")
                    if report["error"]:
                        raise RuntimeError(report["error"])
                    samples.append(dict(at=timestamp(), browser=report, processes=statistics(cdp)))
                    save(args.evidence, dict(start=at, target_s=args.seconds, samples=samples))
                final = page.evaluate("window.endSoak()")
                end, elapsed = timestamp(), monotonic() - start
                browser.close()
                pids = {p["pid"] for sample in samples for p in sample["processes"]}
                remaining = subprocess.run(["ps", "-o", "pid=", "-p", ",".join(map(str, pids))],
                                           capture_output=True, text=True).stdout.split()
                assert elapsed >= args.seconds and not final["error"] and not any(final["released"].values())
                save(args.evidence, dict(start=at, end=end, target_s=args.seconds, elapsed_s=elapsed,
                                         samples=samples, final=final, browser_pids_remaining=remaining))
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
