"""Exercise the full-body controls in a real WebGL2 preview and capture its video."""
import argparse
from base64 import b64decode
from math import isclose
from pathlib import Path
import subprocess
from threading import Thread

from r05_live import DEFAULT_CHROME, save, sync_playwright
from r09_full_body import server_for

OBSERVE = """() => {
  window.motionFrames = [];
  window.motionVideo = [];
  window.recordMotion = false;
  let last = -Infinity;
  window.addEventListener('studio-motion-frame', ({detail}) => {
    window.motionFrames.push(detail);
    const now = performance.now();
    if (!window.recordMotion || !detail.drew || now - last < 32) return;
    last = now;
    const images = [...document.querySelectorAll('.r05-stage canvas')].map(source => {
      const frame = document.createElement('canvas');
      frame.width = source.width * 2;
      frame.height = source.height;
      const ctx = frame.getContext('2d');
      for (const [index, color] of ['#f5f5f5', '#222222'].entries()) {
        ctx.fillStyle = color;
        ctx.fillRect(index * source.width, 0, source.width, source.height);
        ctx.drawImage(source, index * source.width, 0);
      }
      return frame.toDataURL('image/png').split(',')[1];
    });
    window.motionVideo.push({now, images});
  });
}"""


def motion(page, state, side=None):
    page.wait_for_function("""([state, side]) => {
        const p = avatarStudio.snapshot().packet;
        return p?.movement[2] === state && (!side || p.facing === side);
    }""", arg=[state, side], timeout=7000)
    return page.evaluate("avatarStudio.snapshot()")


def close_enough(left, right):
    return all(isclose(a, b, abs_tol=1e-10) for a, b in zip(left, right, strict=True))


def check_frames(frames):
    switches, stages = [], {side: set() for side in ("left", "right")}
    prior = None
    for frame in frames:
        pose = frame["packet"]
        assert frame["poseGeneration"] == pose["generation"] and frame["poseTime"] == pose["time"]
        stages[pose["facing"]].add(pose["cycle"])
        for foot in pose["feet"]:
            if foot["contact"] == "support":
                assert close_enough(foot["anchor"], foot["world"])
        if prior:
            assert pose["sequence"] > prior["sequence"] and pose["generation"] >= prior["generation"]
            if pose["facing"] != prior["facing"]:
                assert prior["movement"] == pose["movement"] == ["DoubleSupport", "Neutral", "Idle"]
                assert close_enough(pose["rootOffset"], prior["rootOffset"])
                assert pose["generation"] > prior["generation"]
                for foot, previous in zip(pose["feet"], prior["feet"], strict=True):
                    assert foot["side"] == previous["side"] and not close_enough(foot["anchor"], previous["anchor"])
                    assert close_enough(foot["anchor"], foot["landing"]) and close_enough(foot["local"], [0, 0])
                switches.append(dict(before=prior, after=pose))
        prior = pose
    assert all(set(("start", "steady", "brake", "idle")) <= modes for modes in stages.values())
    assert len(switches) >= 2
    return dict(switches=switches, stages={side: sorted(modes) for side, modes in stages.items()})


def exercise(page, url):
    page.add_init_script(f"({OBSERVE})();")
    page.goto(url)
    start = motion(page, "Idle", "left")
    page.evaluate("window.recordMotion = true")
    page.click("#play")
    motion(page, "Walking", "left")
    page.click("#pause")
    paused = motion(page, "Paused", "left")
    page.wait_for_timeout(230)
    held = page.evaluate("avatarStudio.snapshot()")
    assert held["packet"] == paused["packet"] and held["views"] == paused["views"]
    page.click("#pause")
    motion(page, "Walking", "left")
    page.select_option("#direction", "right")
    motion(page, "Braking", "left")
    motion(page, "Walking", "right")
    page.click("#stop")
    motion(page, "Braking", "right")
    end = motion(page, "Idle", "right")
    page.evaluate("window.recordMotion = false")
    assert close_enough(start["packet"]["rootOffset"], end["packet"]["rootOffset"])
    assert frame_status(page, start["packet"]) == "stale"
    assert page.evaluate("avatarStudio.snapshot()") == end

    page.click("#play")
    starting = motion(page, "Starting", "right")
    page.evaluate("""() => {
        avatarStudio.request('play');
        avatarStudio.request('stop');
        avatarStudio.request('stop');
    }""")
    stopped = motion(page, "Idle", "right")
    assert stopped["packet"]["generation"] == starting["packet"]["generation"] + 1
    assert isclose(stopped["packet"]["rootOffset"][0] - end["packet"]["rootOffset"][0], 18, abs_tol=1e-10)

    page.click("#play")
    motion(page, "Starting", "right")
    page.evaluate("""() => {
        avatarStudio.request('face-left');
        avatarStudio.request('face-right');
        avatarStudio.request('face-left');
    }""")
    motion(page, "Walking", "left")
    page.click("#stop")
    motion(page, "Idle", "left")
    frames = page.evaluate("motionFrames")
    summary = check_frames(frames)
    summary.update(frames=len(frames), earlyStop=stopped["packet"], repeatedPlayStop=True,
                   pausedZeroUploads=True, retiredRequestRejected=True, returnedRoot=end["packet"]["rootOffset"])
    video = page.evaluate("motionVideo")
    before_reload = page.evaluate("avatarStudio.snapshot().packet")
    page.reload()
    after_reload = motion(page, "Idle", "left")
    assert close_enough(after_reload["packet"]["rootOffset"], before_reload["rootOffset"])
    page.select_option("#direction", "right")
    rebound = motion(page, "Idle", "right")
    assert close_enough(rebound["packet"]["rootOffset"], before_reload["rootOffset"])
    assert frame_status(page, before_reload) == "stale"
    summary["reloadAndRebind"] = rebound["packet"]
    final = page.evaluate("avatarStudio.dispose()")
    assert not final["error"] and all(not any(items.values()) for items in final["released"].values())
    return summary, frames, video, final


def frame_status(page, old):
    return page.evaluate("""async old => {
      await new Promise(resolve => setTimeout(resolve, 20));
      return avatarStudio.present(old);
    }""", old)


def encode(output, video):
    assert len(video) > 25
    first = video[0]["now"]
    times = [(row["now"] - first) / 1000 for row in video]
    for index, name in enumerate(("186x248", "372x496")):
        directory = output / f"frames-{name}"
        directory.mkdir()
        images = [b64decode(row["images"][index]) for row in video]
        for number, data in enumerate(images):
            (directory / f"{number:04}.png").write_bytes(data)
        timeline = []
        for number in range(len(times) - 1):
            timeline.extend((f"file '{number:04}.png'", f"duration {times[number + 1] - times[number]:.6f}"))
        timeline.append(f"file '{len(times) - 1:04}.png'")
        index_file = directory / "frames.txt"
        index_file.write_text("\n".join(timeline) + "\n")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "concat", "-i", str(index_file),
                        "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "fast",
                        "-movflags", "+faststart", str(output / f"D36-{name}-light-dark.mp4")], check=True)
    return dict(frames=len(times), duration_s=times[-1], matteOrder=["light", "dark"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("materials", "s04", "s05", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700)
    with server_for(args.materials, {"left": args.s04, "right": args.s05}) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=DEFAULT_CHROME,
                    args=["--disable-background-networking", "--use-angle=metal"])
                try:
                    page = browser.new_page()
                    summary, frames, video, final = exercise(page, f"http://127.0.0.1:{server.server_port}/live")
                finally:
                    browser.close()
        finally:
            server.shutdown()
            worker.join()
    save(args.output / "control-frames.json", frames)
    save(args.output / "control.json", dict(summary=summary, final=final))
    summary["video"] = encode(args.output, video)
    save(args.output / "control.json", dict(summary=summary, final=final))


if __name__ == "__main__":
    main()
