"""Render verified DeepSeek frames through the native portrait view into a private review gallery."""

import argparse
from datetime import datetime, timezone
from html import escape
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pet.workshop_inputs import asset_provenance, load_inputs, prepare_output, review_scenes


HERE = Path(__file__).resolve().parent


def build(output):
    binary = output / "WorkshopVisualReview"
    subprocess.run(["xcrun", "--sdk", "macosx", "clang++", "-fobjc-arc", "-std=c++17", "-O2",
                    "-DPET_INSTRUMENTATION", "-mmacosx-version-min=15.0",
                    "-framework", "AppKit", "-framework", "Foundation", "-framework", "MetalKit",
                    "-framework", "QuartzCore", HERE / "PortraitView.mm", HERE / "WorkshopPlayer.mm",
                    HERE / "WorkshopVisualReview.mm", "-o", binary], check=True)
    return binary


def gallery(manifest):
    synthetic = manifest["source_kind"] == "synthetic"
    source = "合成夹具 · 用于检查渲染工具" if synthetic else "已校验原素材 · DeepSeek 本机审阅"
    cards = []
    for scene in manifest["scenes"]:
        pictures = []
        for image in scene["images"]:
            filename = image["file"]
            if not re.fullmatch(r"[A-Za-z0-9_-]+\.png", filename):
                raise ValueError("unexpected native image filename")
            label = f"{image['render_scale']}× · {image['background']} · {image['width_px']}×{image['height_px']} px"
            pictures.append(f'<figure><a href="{filename}" target="_blank" rel="noopener"><img src="{filename}" '
                            f'width="186" height="248" alt="{escape(scene["name"], quote=True)}"></a>'
                            f'<figcaption>{escape(label)}</figcaption></figure>')
        details = "半身表情" if scene["kind"] == "expression" else "全身待机"
        if scene["kind"] == "frame":
            details = f'原动作第 {scene["frame_index"] + 1} 帧 · 配置 {scene["duration_ms"]} ms'
            if scene.get("mirror"):
                details += " · 水平镜像"
        cards.append(f'<section class="scene" data-id="{escape(scene["id"], quote=True)}">'
                     f'<div class="scene-title"><div><h2>{escape(scene["name"])}</h2><p>{escape(details)}</p></div>'
                     '<label>审阅结果 <select><option value="pending">未审阅</option><option value="passed">通过</option>'
                     '<option value="needs_revision">需修订</option></select></label></div>'
                     f'<div class="images">{"".join(pictures)}</div>'
                     '<label class="note">观察记录<textarea rows="2" placeholder="脸部与头饰、透明边缘、脚底位置、左右差异…"></textarea></label></section>')
    review = {"schema_version": 1, "source_kind": manifest["source_kind"], "capture": "native_offscreen",
              "visual_status": "pending", "source_commit": manifest.get("source_commit"),
              "generated_at": manifest["generated_at"], "assets": manifest["assets"],
              "scenes": [{"id": s["id"], "name": s["name"], "status": "pending", "notes": ""}
                         for s in manifest["scenes"]]}
    serialized = json.dumps(review, ensure_ascii=False).replace("<", "\\u003c")
    return '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>DeepSeek · 原生外观审阅</title><style>
:root{font-family:system-ui,-apple-system,"PingFang SC",sans-serif;color:#1f2d3e;background:#eef1f5;color-scheme:light}
*{box-sizing:border-box}body{margin:0}main{max-width:1100px;margin:auto;padding:36px 24px 72px}header{padding:12px 0 26px}
.eyebrow{font-size:12px;font-weight:700;letter-spacing:.12em;color:#48627e}h1{font-size:32px;margin:12px 0}h2{font-size:18px;margin:0}
p{line-height:1.7;margin:6px 0;color:#56667a}.source{display:inline-block;background:#dce8f4;border-radius:6px;padding:6px 10px;font-size:13px}
.toolbar{display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin:22px 0}button{font:inherit;border:0;border-radius:7px;padding:10px 16px;background:#284b70;color:white;cursor:pointer}
.scene{background:white;border:1px solid #d8e0e9;border-radius:12px;padding:20px;margin:18px 0}.scene-title{display:flex;justify-content:space-between;gap:18px;align-items:start;flex-wrap:wrap}
.scene-title p{font-size:13px}label{font-size:13px;color:#506176}select{padding:7px;border:1px solid #bfcbd7;border-radius:5px;background:white;font:inherit}
.images{display:grid;grid-template-columns:repeat(auto-fit,minmax(196px,1fr));gap:12px;margin:18px 0}figure{margin:0;display:flex;flex-direction:column;align-items:center}
img{width:186px;height:248px;display:block;border-radius:4px;outline:1px solid #d5dce5}figcaption{font-size:11px;color:#67788c;padding-top:9px}
.note{display:block}textarea{width:100%;resize:vertical;display:block;margin-top:7px;padding:10px;font:inherit;border:1px solid #d0d9e3;border-radius:6px}
details{border-left:3px solid #b5c7d9;padding:10px 14px;margin-top:16px;font-size:13px}summary{cursor:pointer;font-weight:600}
@media(max-width:480px){main{padding:20px 12px}h1{font-size:27px}.scene{padding:14px}.images{grid-template-columns:1fr}}
</style></head><body><main><header><div class="eyebrow">U-AETHERIA / APPEARANCE REVIEW</div>
<h1>DeepSeek · 原生外观审阅</h1><span class="source">''' + escape(source) + '''</span>
<p>同一原生图像视图，186 × 248 逻辑点；逐格比较浅色、深色背景与 1×、2× 离屏渲染密度。点击画面查看原始像素。</p>
<details><summary>本次检查范围</summary><p>对照脸部与头饰、透明边缘、脚底位置、表情辨识和左右镜像。动作帧逐张静态捕获；动画时间记录由原生动作验收提供。离屏密度不等于实际显示器 backing scale，当前结果默认未审阅。</p>
<p>对应 ART-QA-02 / 03 / 04 / 05 / 06 / 13。审阅记录只描述这次视觉检查，不改变角色资产、Core 状态或发行资格。</p></details>
<div class="toolbar"><button id="export">导出审阅记录</button><span id="progress"></span></div></header>''' + "".join(cards) + '''
</main><script id="review-data" type="application/json">''' + serialized + '''</script><script>
const review=JSON.parse(document.getElementById("review-data").textContent);
const scenes=[...document.querySelectorAll(".scene")];
function collect(){return scenes.map((el,i)=>({...review.scenes[i],status:el.querySelector("select").value,notes:el.querySelector("textarea").value}));}
function progress(){const rows=collect();document.getElementById("progress").textContent=`已审阅 ${rows.filter(r=>r.status!=="pending").length} / ${rows.length}`;}
document.addEventListener("change",progress);progress();
document.getElementById("export").addEventListener("click",()=>{
 const rows=collect(),complete=rows.every(r=>r.status!=="pending"),passed=rows.every(r=>r.status==="passed");
 const result={...review,reviewed_at:new Date().toISOString(),visual_status:!complete?"pending":passed?"passed":"needs_revision",scenes:rows};
 const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)+"\\n"],{type:"application/json"}));
 const link=document.createElement("a");link.href=url;link.download="deepseek-visual-review.json";link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
});</script></body></html>'''


def run(pack, synthetic, output):
    if sys.platform != "darwin":
        raise RuntimeError("native portrait review requires macOS")
    options, media = load_inputs(pack, synthetic=synthetic)
    destination = prepare_output(output)
    metadata = {"source_kind": "synthetic" if synthetic else "audited-original",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "platform": platform.platform(), "machine": platform.machine(),
                "ci_head_sha": os.environ.get("APPEARANCE_HEAD_SHA"),
                "assets": asset_provenance(media), "visual_status": "pending"}
    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True)
    metadata["source_commit"] = result.stdout.strip() if result.returncode == 0 else None
    try:
        with TemporaryDirectory(prefix="aeth-visual-") as temporary:
            work = Path(temporary)
            routes = {}
            for index, (route, (data, _)) in enumerate(sorted(media.items())):
                path = work / f"asset-{index}"
                path.write_bytes(data)
                routes[route] = str(path)
            config = work / "input.json"
            config.write_text(json.dumps({"options": options, "assets": routes, "scenes": review_scenes(options)}, ensure_ascii=False))
            environment = os.environ.copy()
            # This tool owns its complete export; avoid an inherited per-assignment export.
            environment.pop("AETHERIA_WORKSHOP_CAPTURE", None)
            subprocess.run([build(work), config, destination], env=environment, check=True)
        native = json.loads((destination / "manifest.json").read_text())
        manifest = {**native, **metadata}
        for scene in manifest["scenes"]:
            for image in scene["images"]:
                if not re.fullmatch(r"[A-Za-z0-9_-]+\.png", image["file"]):
                    raise ValueError("unexpected native image filename")
                data = (destination / image["file"]).read_bytes()
                image.update(sha256=sha256(data).hexdigest(), size_bytes=len(data))
        (destination / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        (destination / "index.html").write_text(gallery(manifest))
    except BaseException as error:
        (destination / "failure.json").write_text(json.dumps({**metadata, "status": "failed",
                                                              "error_type": type(error).__name__, "error": str(error)}, ensure_ascii=False, indent=2) + "\n")
        raise
    print(json.dumps({"output": str(destination), "scenes": len(manifest["scenes"]),
                      "images": sum(len(s["images"]) for s in manifest["scenes"]),
                      "source_kind": manifest["source_kind"], "visual_status": "pending"}, ensure_ascii=False))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--pack", type=Path, help="Directory of the pinned original DeepSeek selection")
    source.add_argument("--synthetic", action="store_true", help="Generated test pixels, not character artwork")
    cli.add_argument("--output", type=Path, required=True, help="New private directory outside the repository")
    args = cli.parse_args()
    run(args.pack, args.synthetic, args.output)
