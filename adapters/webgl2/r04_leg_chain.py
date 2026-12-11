"""Compare native S05 against the Studio WebGL2 limb meshes using real layers."""
import argparse
from base64 import b64decode
from fractions import Fraction as F
from functools import partial
from hashlib import sha256
from http.server import HTTPServer
from pathlib import Path
import subprocess
import sys
from threading import Thread

import numpy as np
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "loco"))
from loco2.assets import digest
from loco2.plan import Cycle, Stage
from tools.certify_b import save
from r04_assets import ASSET_IDS, G03_BOX, g03_strength
from r04_dense import MODES
from r04_profiles import load_profile
from s04_walk import StaggeredPlan
from verify_controls import packet

from studio.server import Workshop
from verify import DEFAULT_CHROME

SIDES = {"L": "left", "R": "right"}
ATLAS_SIZE = (512, 3072)
COUNT = 49
PACKAGE = "/package/legs/"


def bounds(part):
    x, y = part.xy
    return (x - 1, y - 1, x + part.image.width + 1, y + part.image.height + 1)


def package_parts(rig, materials, output):
    n = rig.native
    increment = ASSET_IDS["s05"]
    test_part = n.Part(increment, Image.open(materials / f"{increment}.png").convert("RGBA"), G03_BOX[:2])
    ordered = [test_part, *(rig.scene.parts[name] for name in n.STACK)]
    bindings = {}
    for part in ordered:
        group = "L-leg" if part.name == increment else n.ATTACHMENT.get(part.name)
        mode = "fixed" if not group else "row" if group.endswith("leg") else "rigid"
        bindings[part.name] = (mode, group[0] if group else None, "hip" if mode == "row" else None)
    chart = package_registered(rig, output, ordered, bindings)
    return dict(chart, clipSize=ATLAS_SIZE,
                hipCurve=list(zip(n.HIP_PROFILE_Y.tolist(), n.HIP_PROFILE_W.tolist())))


def package_registered(rig, output, parts, bindings):
    entries = []
    for index, part in enumerate(parts):
        mode, side, curve = bindings[part.name]
        rgba = np.asarray(part.image)
        image = Image.fromarray(np.pad(rgba, ((1, 1), (1, 1), (0, 0))))
        texture = f"part-{index:02}.png"
        image.save(output / texture)
        entries.append(dict(id=part.name, mode=mode, side=SIDES.get(side), curve=curve, bounds=bounds(part), texture=texture,
                            original_rgba8_sha256=sha256(rgba.tobytes()).hexdigest(),
                            padded_png_sha256=digest(output / texture)))
    return dict(size=[1086, 1448], facing=rig.spec["facing"], parts=entries)


def pack_masks(parts, masks):
    width, height = ATLAS_SIZE
    atlas = np.zeros((height, width), np.uint8)
    clips, opacity = {}, {}
    row = 0
    for part in parts:
        if not part.visible:
            opacity[part.name] = 0
            continue
        mask = masks.get(part.name)
        if mask is None:
            continue
        values = np.asarray(mask, dtype=np.uint8)
        h, w = values.shape
        if not values.any():
            opacity[part.name] = 0
            continue
        if w > width or row + h > height:
            raise ValueError("Native alpha masks exceed the experiment's atlas")
        atlas[row:row+h, :w] = values
        clips[part.name] = [*map(int, part.xy), w, h, 0, row]
        row += h
    return atlas[:max(1, row)], clips, opacity


def frames(rig, engine, candidate, output):
    n = rig.native
    plan = StaggeredPlan(rig.spec, candidate, Stage((0, 0), 1241))
    rate = candidate.speed("low")
    rows = []
    for mode in MODES:
        plan.cycle = Cycle(1, mode, F(0), F(0), 16 if mode == "steady" else 8, rate, rate)
        for index in range(COUNT):
            u = F(index, COUNT - 1)
            plan.active_s = plan.cycle.time_at_phase(u)
            plan.now = F(len(rows), 60)
            walk = plan.snapshot()
            pose = rig.pose({foot.side: foot.chain_px for foot in walk.feet})
            result = engine.evaluate(walk)
            parts = rig.scene.stack(pose)
            increment = parts[0]
            masks = {part.name: part.mask for part in parts}
            if increment.visible:
                x, y = increment.xy
                w, h = increment.image.size
                masks[increment.name] = (rig.scene.expected[y:y+h, x:x+w, 3] >= 128).astype(np.uint8)*255
            atlas, clips, opacity = pack_masks(parts, masks)
            if increment.visible:
                opacity[increment.name] = g03_strength(pose.chains["L"], pose.chains["R"], n.smooth)
            name = f"mask-{len(rows):03}.png"
            Image.fromarray(atlas).save(output / name)
            rows.append(dict(mode=mode, phase=str(u), motion=packet(walk, 1, plan.scale),
                             clips=clips, opacity=opacity, atlas=name,
                             native_root=walk.root_world,
                             soles={foot.side: list(actual.rigid_source_xy_px)
                                    for foot, actual in zip(walk.feet, result.feet, strict=True)}))
            native = Image.frombytes("RGBA", result.size, result.rgba8)
            native.crop(rig.verify.LOWER).save(output / f"native-{len(rows)-1:03}.png")
    return rows


VERIFY = """async ({chart, rows, region, contacts}) => {
  const {bindChart} = await import('/package/legs/row-rig.mjs');
  const {PoseEvaluator} = await import('/pose-runtime.mjs');
  const {WebGLPoseRenderer} = await import('/webgl-adapter.mjs');
  const {recipe, geometry} = bindChart(chart);
  const adapter = new WebGLPoseRenderer(document.createElement('canvas'), {clipAtlasSize:chart.clipSize});
  const evaluator = new PoseEvaluator(recipe, geometry);
  await adapter.load(chart.size, geometry.parts, part => ({
    url:'/package/legs/' + part.texture, key:part.padded_png_sha256}));
  const gl = adapter.gl;
  const renderer = gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
  const [width, height] = chart.size;
  const [x, y, r, b] = region;
  const atlasCanvas = document.createElement('canvas');
  const source = atlasCanvas.getContext('2d', {willReadFrequently:true});
  const atlas = new Uint8Array(chart.clipSize[0] * chart.clipSize[1]);
  const encode = pixels => {
    let data = '';
    for (let i = 0; i < pixels.length; i += 8192) data += String.fromCharCode(...pixels.subarray(i, i + 8192));
    return btoa(data);
  };
  const crop = pixels => {
    const result = new Uint8Array((r-x)*(b-y)*4);
    for (let j = y; j < b; j++) {
      const start = ((height-1-j)*width+x)*4;
      result.set(pixels.subarray(start, start+(r-x)*4), (j-y)*(r-x)*4);
    }
    return result;
  };
  const results = [];
  let neutral, peakTarget = 0, peakVertex = 0, peakStageRoot = 0, protectedChanges = 0, badClip = false;
  let stage = null;
  for (const row of rows) {
    const result = evaluator.evaluateMotion(row.motion, {time:row.motion.time, generation:row.motion.generation});
    if (result.status !== 'ok') throw Error('Motion packet rejected');
    const frame = result.frame;
    peakStageRoot = Math.max(peakStageRoot, Math.abs(frame.rootOffset[0] - row.native_root[2]*1241));
    const feet = Object.fromEntries(row.motion.feet.map(foot => [foot.side, foot]));
    for (const [i, target] of frame.parts.entries()) {
      target.opacity = row.opacity[target.id] ?? 1;
      target.clip = row.clips[target.id];
      const part = geometry.parts[i];
      if (part.mode === 'rigid') {
        const foot = feet[part.side];
        const [cx,cy] = contacts[part.side];
        const [, , dx, , , dy] = target.matrix;
        const native = row.soles[part.side === 'left' ? 'L' : 'R'];
        peakTarget = Math.max(peakTarget, Math.hypot((cx+dx)-native[0], (cy+dy)-native[1]));
        if (frame.contacts[part.side] !== foot.contact) throw Error('Lost contact state');
      } else if (part.mode === 'row') {
        const foot = feet[part.side];
        for (const [vertex, [sx, sy]] of part.geometry.vertices.entries()) {
          const weight = part.deformation.vertex_weights[vertex][part.side];
          const [tx, ty] = target.vertices[vertex];
          peakVertex = Math.max(peakVertex, Math.hypot(tx-sx-weight*foot.local[0], ty-sy-weight*foot.local[1]));
        }
      }
    }
    const bitmap = await createImageBitmap(await (await fetch('/package/legs/' + row.atlas)).blob(),
      {colorSpaceConversion:'none'});
    atlasCanvas.width = bitmap.width;
    atlasCanvas.height = bitmap.height;
    source.drawImage(bitmap, 0, 0);
    bitmap.close();
    const bytes = source.getImageData(0, 0, atlasCanvas.width, atlasCanvas.height).data;
    for (let i = 0; i < bytes.length; i += 4) atlas[i/4] = bytes[i];
    // Compare in registered character space. The world offset was verified above.
    const local = {...frame, rootOffset:[0,0]};
    const pixels = adapter.draw(local, {synchronize:true, clipAtlas:atlas});
    neutral ??= pixels.slice();
    for (let j = 0; j < pixels.length; j += 4) {
      const py = height-1-Math.floor(j/(width*4));
      if (py < 1026 && (pixels[j] !== neutral[j] || pixels[j+1] !== neutral[j+1] ||
          pixels[j+2] !== neutral[j+2] || pixels[j+3] !== neutral[j+3])) protectedChanges++;
    }
    results.push(encode(crop(pixels)));
    if (row.mode === 'steady' && row.phase === '1') {
      const localPixels = pixels.slice();
      const staged = adapter.draw(frame, {synchronize:true, clipAtlas:atlas});
      const dx = frame.rootOffset[0];
      if (!Number.isInteger(dx) || dx <= 0 || frame.rootOffset[1] !== 0) throw Error('Invalid stage witness');
      stage = {channelsDifferent:0, maxChannelDelta:0, a128Different:0};
      for (let j = 0; j < height; j++) {
        for (let i = 0; i < width; i++) {
          const base = (j*width+i)*4;
          const shifted = base-dx*4;
          for (let c = 0; c < 4; c++) {
            const expected = i >= dx ? localPixels[shifted+c] : 0;
            const delta = Math.abs(staged[base+c] - expected);
            if (delta) stage.channelsDifferent++;
            stage.maxChannelDelta = Math.max(stage.maxChannelDelta, delta);
            if (c === 3 && (staged[base+c] >= 128) !== (expected >= 128)) stage.a128Different++;
          }
        }
      }
    }
    if (results.length === 2) {
      const clipped = local.parts.find(part => part.clip);
      const saved = clipped.clip;
      clipped.clip = [0, 0, 8, 8, chart.clipSize[0], 0];
      try { adapter.draw(local, {clipAtlas:atlas}); }
      catch (e) { badClip = e.message === 'Invalid clip region'; }
      clipped.clip = saved;
    }
  }
  const final = adapter.read();
  let finalDifferent = 0;
  for (let i = 0; i < final.length; i += 4) {
    if (final[i] !== neutral[i] || final[i+1] !== neutral[i+1] ||
      final[i+2] !== neutral[i+2] || final[i+3] !== neutral[i+3]) finalDifferent++;
  }
  const report = {...adapter.report};
  adapter.dispose();
  return {results, neutral:encode(neutral), renderer, peakTarget, peakVertex, peakStageRoot,
    finalDifferent, protectedChanges, stage, badClip, report, released:adapter.ownership()};
}"""


class WitnessWorkshop(Workshop):
    def do_GET(self):
        if self.local() and self.path == PACKAGE + "row-rig.mjs":
            self.send_data(Path(__file__).with_name("row-rig.mjs").read_bytes(), "text/javascript")
        else:
            super().do_GET()


def run_browser(args, output, parameters):
    files = {p.name: p.read_bytes() for p in output.glob("*.png") if not p.name.startswith("native-")}
    handler = partial(WitnessWorkshop, catalog={"legs": {"name": "S05 review", "files": files}})
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=args.chrome,
                    args=["--disable-background-networking", "--use-angle=metal"])
                page = browser.new_page()
                # Establish the loopback origin without loading the workshop UI.
                page.goto(f"http://127.0.0.1:{server.server_port}/catalog")
                return page.evaluate(VERIFY, parameters)
        finally:
            server.shutdown()
            worker.join()


def premultiply(image):
    pixels = np.asarray(image).astype(np.uint16)
    pixels[..., :3] = (pixels[..., :3]*pixels[..., 3:4]+127)//255
    return pixels.astype(np.uint8)


def quality(report, rig, chart, rows, input_dir, output):
    width, height = chart["size"]
    neutral = np.frombuffer(b64decode(report.pop("neutral")), np.uint8).reshape(height, width, 4)[::-1]
    reference = premultiply(rig.scene.expected)
    delta = np.abs(neutral.astype(np.int16)-reference)
    report["neutral"] = dict(reference_rgba8_sha256=rig.spec["frozen_neutral_rgba8_sha256"],
                             gpu_reference_premult_max=int(delta.max()),
                             gpu_reference_a128_difference=int(((neutral[..., 3] >= 128) !=
                                                                  (reference[..., 3] >= 128)).sum()))
    x, y, r, b = rig.check.BOX if chart["facing"] == "left" else rig.verify.LOWER
    shape = (b-y, r-x, 4)
    connectivity = {i: ndimage.generate_binary_structure(2, i) for i in (1, 2)}

    def enclosed(mask, connected):
        return ndimage.binary_fill_holes(mask, structure=connected) & ~mask

    baseline = {key: enclosed(neutral[y:b, x:r, 3] >= 128, conn) for key, conn in connectivity.items()}
    metrics, gallery, frames_for_video = [], {}, []
    for i, (row, data) in enumerate(zip(rows, report.pop("results"), strict=True)):
        gpu = np.frombuffer(b64decode(data), np.uint8).reshape(shape)
        raw = Image.open(input_dir/f"native-{i:03}.png").convert("RGBA")
        cpu = premultiply(raw)
        delta = np.abs(gpu.astype(np.int16)-cpu)
        mask = gpu[..., 3] >= 128
        changed = (mask != (cpu[..., 3] >= 128))
        metrics.append(dict(mode=row["mode"], phase=row["phase"], a128_diff=int(changed.sum()),
                            channel_delta_max=int(delta.max()), channel_delta_mean=float(delta.mean()),
                            new_closed4=int((enclosed(mask, connectivity[1]) & ~baseline[1]).sum()),
                            new_closed8=int((enclosed(mask, connectivity[2]) & ~baseline[2]).sum())))
        frames_for_video.append((row["mode"], gpu, cpu))
        if row["phase"] == "1/2":
            gallery[row["mode"]] = (gpu, cpu, changed)
    report["frames"] = metrics
    report["parts"] = dict(total=len(chart["parts"]), flexible=sum(p["mode"] == "row" for p in chart["parts"]),
                           rigid=sum(p["mode"] == "rigid" for p in chart["parts"]))
    report["topology_peak"] = {k:max(row[k] for row in metrics) for k in ("new_closed4", "new_closed8")}
    report["dynamic_peak_a128_difference"] = max(row["a128_diff"] for row in metrics)
    save(output / "leg-chain-quality.json", report)
    assert report["finalDifferent"] == report["protectedChanges"] == 0
    assert report["stage"]["maxChannelDelta"] <= 1 and report["stage"]["a128Different"] == 0, report["stage"]
    assert report["neutral"]["gpu_reference_premult_max"] <= 1
    assert report["neutral"]["gpu_reference_a128_difference"] == 0
    assert not any(report["topology_peak"].values())
    assert report["peakTarget"] < 1e-9 and report["peakVertex"] < 1e-9 and report["peakStageRoot"] < 1e-9
    assert report["badClip"] and not any(report["released"].values())
    comparison_video(output, frames_for_video)
    board = Image.new("RGB", (3*(r-x), len(gallery)*(b-y+22)), (237, 230, 221))
    draw = ImageDraw.Draw(board)
    for i, (mode, (gpu, cpu, changed)) in enumerate(gallery.items()):
        top = i*(b-y+22)
        draw.text((6, top+4), f"{mode} 1/2    native / WebGL2 / A128 difference", fill=(25,25,25))
        for col, data in enumerate((cpu, gpu)):
            board.paste(matte(data), (col*(r-x), top+22))
        diff = Image.new("RGB", (r-x, b-y), (236, 236, 236))
        diff.paste((231,63,81), mask=Image.fromarray(changed.astype(np.uint8)*255))
        board.paste(diff, (2*(r-x), top+22))
    board.save(output / "leg-chain-comparison.png")
    print({key: value for key, value in report.items() if key != "frames"}, flush=True)


def matte(data):
    alpha = data[..., 3:4].astype(np.uint16)
    rgb = data[..., :3].astype(np.uint16) + ((255-alpha)*236+127)//255
    return Image.fromarray(np.minimum(rgb, 255).astype(np.uint8))


def comparison_video(output, frames):
    height, width = frames[0][1].shape[:2]
    size = width*2, height+(height % 2)
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{size[0]}x{size[1]}", "-r", "48", "-i", "-", "-an", "-c:v", "libx264",
               "-threads", "2", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
               str(output/"leg-chain-native-vs-webgl2.mp4")]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        for mode, gpu, cpu in frames:
            board = Image.new("RGB", size, (236, 236, 236))
            board.paste(matte(cpu))
            board.paste(matte(gpu), (width, 0))
            pixels = board.tobytes()
            encoder.stdin.write(pixels)
            if mode == "steady":
                encoder.stdin.write(pixels)
        encoder.stdin.close()
        assert encoder.wait() == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chrome", default=DEFAULT_CHROME)
    args = parser.parse_args()
    inputs = args.output / "private-input"
    inputs.mkdir(parents=True, exist_ok=False, mode=0o700)
    candidate, rig, engine, _ = load_profile("s05", args.materials)
    chart = package_parts(rig, args.materials, inputs)
    rows = frames(rig, engine, candidate, inputs)
    contacts = {SIDES[side]: rig.contact[side]["source_xy_px"] for side in SIDES}
    parameters = dict(chart=chart, rows=rows, region=rig.verify.LOWER, contacts=contacts)
    save(inputs / "review-input.json", parameters)
    report = run_browser(args, inputs, parameters)
    quality(report, rig, chart, rows, inputs, args.output)


if __name__ == "__main__":
    main()
