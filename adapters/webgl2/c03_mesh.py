"""Chrome/ANGLE Metal phase, pixel and timing checks for the private C03 package."""
import argparse
from base64 import b64decode
from functools import partial
from hashlib import sha256
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
import json
import subprocess

import numpy as np
from PIL import Image
from playwright.sync_api import expect, sync_playwright
from scipy import ndimage

from studio.server import Workshop

from verify import DEFAULT_CHROME


VERIFY = """async key => {
  const {PoseEvaluator} = await import('/pose-runtime.mjs');
  const {WebGLPoseRenderer} = await import('/webgl-adapter.mjs');
  const base = '/package/' + key + '/';
  const [recipe, geo, manifest] = await Promise.all(
    ['recipe.json','geometry.json','manifest.json'].map(name => fetch(base + name).then(r => r.json())));
  const canvas = document.createElement('canvas');
  document.body.append(canvas);
  const adapter = new WebGLPoseRenderer(canvas);
  const renderer = adapter.gl.getParameter(adapter.gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
  const textures = part => ({url:base+part.texture, key:manifest.files[part.texture].sha256});
  await adapter.load(recipe.canvas.size, geo.parts, textures);
  const evaluator = new PoseEvaluator(recipe, geo);
  const targets = geo.parts.filter(part => part.deformation);
  if (targets.length !== 1) throw Error('Expected a single flexible region');
  const part = targets[0];
  const parameter = Object.keys(part.deformation.controls)[0];
  const [width, height] = recipe.canvas.size;
  const [x0,y0,x1,y1] = part.bounds;
  const margin = Math.ceil(part.deformation.max_offset_px) + 2;
  const x = x0 - margin, y = y0 - margin, r = x1 + margin, b = y1 + margin;
  const crop = pixels => {
    const result = new Uint8Array((r-x)*(b-y)*4);
    for (let j = y; j < b; j++) {
      const start = ((height-1-j)*width+x)*4;
      result.set(pixels.subarray(start, start+(r-x)*4), (j-y)*(r-x)*4);
    }
    return result;
  };
  const encode = pixels => {
    let data = '';
    for (let i = 0; i < pixels.length; i += 8192) data += String.fromCharCode(...pixels.subarray(i, i + 8192));
    return btoa(data);
  };
  const neutralPose = evaluator.evaluate();
  const neutral = adapter.draw(neutralPose, {synchronize:true}).slice();
  const affine = new WebGLPoseRenderer(document.createElement('canvas'));
  const rigidGeo = {joint_order:geo.joint_order, parts:geo.parts.map(({deformation,...part})=>part)};
  await affine.load(recipe.canvas.size, rigidGeo.parts, textures);
  const rigid = affine.draw(new PoseEvaluator(recipe, rigidGeo).evaluate(), {synchronize:true});
  let neutralAffinePeak = 0;
  for (let i = 0; i < rigid.length; i++) neutralAffinePeak = Math.max(neutralAffinePeak, Math.abs(rigid[i]-neutral[i]));
  affine.dispose();
  const trace = [];
  const samples = 128;
  let outside = 0;
  for (let i = 0; i <= samples; i++) {
    const time = i / samples;
    const value = i % (samples/2) === 0 ? 0 : Math.sin(time * 2 * Math.PI);
    const pose = evaluator.evaluate({[parameter]:value}, time);
    const target = pose.parts.find(p => p.id === part.id);
    const pixels = adapter.draw(pose, {synchronize:true});
    let changed = 0;
    for (let j = 0; j < pixels.length; j += 4) {
      if (pixels[j] === neutral[j] && pixels[j+1] === neutral[j+1] &&
          pixels[j+2] === neutral[j+2] && pixels[j+3] === neutral[j+3]) continue;
      const index = j/4, px = index % width, py = height-1-Math.floor(index/width);
      if (px < x || px >= r || py < y || py >= b) outside++;
      changed++;
    }
    trace.push({time,value,changed,vertices:target.vertices,pixels:encode(crop(pixels))});
  }
  let foldRejected = false;
  try {
    const bad = evaluator.evaluate();
    const [a,c] = part.geometry.triangles[0];
    const target = bad.parts.find(p => p.id === part.id);
    target.vertices[a] = target.vertices[c];
    adapter.draw(bad);
  } catch(error) { foldRejected = /degenerate/.test(error.message); }
  const gl = adapter.gl;
  const timingBatch = 32;
  const batchedPose = [];
  for (let i = 0; i < 30; i++) {
    const start = performance.now();
    for (let k = 0; k < timingBatch; k++) evaluator.evaluate({[parameter]:Math.cos((i*timingBatch+k)/11)});
    batchedPose.push((performance.now()-start)/timingBatch);
  }
  const timings = [];
  const before = {...adapter.report};
  for (let i = 0; i < 90; i++) {
    const start = performance.now();
    const pose = evaluator.evaluate({[parameter]:Math.cos(i/11)}, i/60);
    const evaluated = performance.now();
    adapter.draw(pose);
    const submitted = performance.now();
    const fence = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
    gl.flush();
    let status;
    const deadline = performance.now() + 2000;
    do {
      await new Promise(requestAnimationFrame);
      status = gl.clientWaitSync(fence, 0, 0);
      if (status === gl.WAIT_FAILED || performance.now() > deadline) throw Error('GPU fence wait failed');
    } while (status === gl.TIMEOUT_EXPIRED);
    gl.deleteSync(fence);
    const completed = performance.now();
    const readStart = performance.now();
    if (i % 10 === 0) adapter.read();
    timings.push({pose_ms:evaluated-start, submission_ms:submitted-evaluated,
      gpu_fence_observed_ms:completed-submitted, read_ms:i%10===0 ? performance.now()-readStart : null});
  }
  const after = {...adapter.report};
  adapter.dispose();
  return {renderer,neutral:encode(neutral),neutralAffinePeak,region:[x,y,r,b],outside,trace,
    part:part.id,grid:part.geometry.grid,foldRejected,measurements:{timings,before,after,batchedPose,timingBatch},
    released:adapter.ownership()};
}"""


def compare(result, reference, output):
    width, height = reference.size
    neutral = np.frombuffer(b64decode(result.pop("neutral")), np.uint8).reshape(height, width, 4)[::-1]
    expected = np.asarray(reference).astype(np.int16)
    expected[:, :, :3] = (expected[:, :, :3].astype(np.int32) * expected[:, :, 3:4] + 127) // 255
    peak = int(np.abs(neutral - expected).max())
    assert peak <= 1 and result["neutralAffinePeak"] <= 1, (peak, result["neutralAffinePeak"])
    assert np.array_equal(neutral[..., 3] >= 128, expected[..., 3] >= 128)
    assert result["outside"] == 0 and result["foldRejected"], (result["outside"], result["foldRejected"])
    x, y, r, b = result["region"]
    local = neutral[y:b, x:r]
    solid = local[..., 3] >= 128
    holes = ndimage.binary_fill_holes(solid) & ~solid
    _, components = ndimage.label(solid)
    patches = []
    for frame in result["trace"]:
        crop = np.frombuffer(b64decode(frame.pop("pixels")), np.uint8).reshape(b-y, r-x, 4)
        mask = crop[..., 3] >= 128
        frame["new_holes"] = int(np.count_nonzero((ndimage.binary_fill_holes(mask) & ~mask) & ~holes))
        _, frame["components"] = ndimage.label(mask)
        frame["crop_sha256"] = sha256(crop.tobytes()).hexdigest()
        assert frame["new_holes"] == 0 and frame["components"] <= components, frame
        patches.append(crop)
    assert all(frame["changed"] == 0 for frame in result["trace"] if frame["value"] == 0)
    assert max(frame["changed"] for frame in result["trace"]) > 500
    assert not any(result["released"].values())
    result["neutral_reference_premult_peak"] = peak
    result["neutral_reference_a128_identical"] = True
    result["baseline_components"] = components
    result["actual_screen_presentations"] = None
    result["native_pixel_change_peak"] = max(frame["changed"] for frame in result["trace"])
    return neutral, patches


def composition(premult, background, size):
    alpha = premult[..., 3:4].astype(np.uint16)
    rgb = premult[..., :3].astype(np.uint16) + (background * (255-alpha) + 127)//255
    return Image.fromarray(np.minimum(rgb, 255).astype(np.uint8)).resize(size, Image.Resampling.LANCZOS)


def videos(output, result, neutral, patches):
    x, y, r, b = result["region"]
    for width, height in ((186, 248), (372, 496)):
        filename = output / f"c03-neutral-vs-flex-{width}.mp4"
        size = (width, height)
        backgrounds = [245, 34]
        static = [composition(neutral, level, size) for level in backgrounds]
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                   "-s", f"{width*2}x{height*2}", "-r", "48", "-i", "-", "-c:v", "libx264", "-crf", "17",
                   "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(filename)]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for index, patch in enumerate(patches):
                image = neutral.copy()
                image[y:b, x:r] = patch
                board = Image.new("RGB", (width*2, height*2))
                for i, level in enumerate(backgrounds):
                    board.paste(static[i], (0, i*height))
                    board.paste(composition(image, level, size), (width, i*height))
                encoder.stdin.write(board.tobytes())
                if index in (0, 32, 96):
                    board.save(output / f"c03-{width}-{index:03}.png")
            encoder.stdin.close()
            assert encoder.wait() == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chrome", default=DEFAULT_CHROME)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    files = {path.relative_to(args.package).as_posix(): path.read_bytes()
             for path in args.package.rglob("*") if path.is_file()}
    handler = partial(Workshop, catalog={"c03": {"name": "c03", "files": files}})
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=args.chrome,
                    args=["--disable-background-networking", "--use-angle=metal"])
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/realtime")
                expect(page.locator("#play")).to_be_enabled(timeout=30000)
                page.locator("#play").click()
                page.wait_for_timeout(160)
                page.locator("#stop").click()
                result = page.evaluate(VERIFY, "c03")
                browser.close()
        finally:
            server.shutdown()
            worker.join()
    with Image.open(args.package / "reference.png") as image:
        neutral, patches = compare(result, image.convert("RGBA"), args.output)
    videos(args.output, result, neutral, patches)
    (args.output / "quality.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
