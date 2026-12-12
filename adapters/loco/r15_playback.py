"""Witness 1× decoding of both two-matte turn exports in local Chrome."""

import argparse
from base64 import b64decode
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from threading import Thread

from .r14_witness import save_json

PLAY = """async url => {
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  video.src = url;
  video.playbackRate = 1;
  document.body.replaceChildren(video);
  await new Promise((resolve, reject) => {
    video.onloadedmetadata = resolve;
    video.onerror = () => reject(new Error(video.error.message));
  });
  const canvas = document.createElement('canvas');
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  const ctx = canvas.getContext('2d');
  const sampleTimes = [0.32, 0.5, 0.66, 0.83, 1, 1.16, 1.33, 1.5];
  const callbacks = [];
  const captures = [];
  const finished = new Promise(resolve => { video.onended = resolve; });
  function observe(now, frame) {
    callbacks.push([now, frame.mediaTime, frame.presentedFrames]);
    if (sampleTimes.length && frame.mediaTime >= sampleTimes[0]) {
      sampleTimes.shift();
      ctx.drawImage(video, 0, 0);
      captures.push([frame.mediaTime, canvas.toDataURL().split(',')[1]]);
    }
    if (!video.ended) video.requestVideoFrameCallback(observe);
  }
  const started = performance.now();
  video.requestVideoFrameCallback(observe);
  await video.play();
  await finished;
  const quality = video.getVideoPlaybackQuality();
  return {duration: video.duration, elapsed: (performance.now()-started)/1000,
          rate: video.playbackRate, callbacks, captures,
          totalFrames: quality.totalVideoFrames, droppedFrames: quality.droppedVideoFrames};
}"""


def main():
    from r05_live import DEFAULT_CHROME, sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("full", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700)
    videos = ("front-right-4step-R", "right-front-4step-R")
    assert all((args.full / group / "turn-60fps.mp4").is_file() for group in videos)
    reports = {}
    handler = partial(SimpleHTTPRequestHandler, directory=args.full)
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=DEFAULT_CHROME,
                    args=["--disable-background-networking", "--autoplay-policy=no-user-gesture-required"])
                try:
                    url = f"http://127.0.0.1:{server.server_port}"
                    page = browser.new_page()
                    page.goto(url)
                    for group in videos:
                        report = page.evaluate(PLAY, f"{url}/{group}/turn-60fps.mp4")
                        captures = report.pop("captures")
                        assert report["rate"] == 1 and len(captures) == 8
                        assert report["elapsed"] > report["duration"] * 0.88
                        for i, (time, png) in enumerate(captures):
                            (args.output / f"{group}-{i}-{time:.3f}.png").write_bytes(b64decode(png))
                        reports[group] = report
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join()
    save_json(args.output / "playback.json", reports)


if __name__ == "__main__":
    main()
