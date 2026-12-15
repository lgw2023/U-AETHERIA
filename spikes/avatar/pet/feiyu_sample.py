#!/usr/bin/env python3
"""Prepare/verify the private Feiyu sample, without changing source art.

Original inputs are explicitly selected directories, searched by approved direct
basenames only. A new repository-external directory receives byte-identical PNGs
deduplicated by SHA-256. The side drawings face left, so walk-left uses them as
stored and walk-right is a horizontal flip at playback. Sole-height differences
already accepted in review stay in the pixels. This local sample is not a
workshop pack and it does not update the asset audit.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

if __package__:
    from . import qiguang_sample as _support
else:
    import qiguang_sample as _support


SCHEMA = "feiyu-native-sample/v1"
CHARACTER = "DeepSeek"
EXPRESSIONS = tuple(f"E{i:02d}" for i in range(1, 9))
EXPRESSION_FORMS = ("full", "q-half", "portrait", "portrait-half")
FORM_SIZE = {
    "q": (1086, 1448),
    "q-half": (1086, 1260),
    "portrait": (1152, 2048),
    "portrait-half": (1152, 1460),
}
SYNTHETIC_SIZE = {"q": (186, 248), "q-half": (186, 216), "portrait": (180, 320), "portrait-half": (180, 228)}
Q_MASTER = "07e6f31b72f52f04b656e067eda4d16470d68cd238d76367f351e6cf5ec299d7"
P_MASTER = "e9a12df649d2fd48e185b1f691aab7ab9714c8567ab1835b73ece5833d36f542"
LABELS = {
    "E01": "自然微笑", "E02": "平静", "E03": "惊讶", "E04": "害羞",
    "E05": "鼓腮", "E06": "闭眼轻笑", "E07": "认真", "E08": "委屈",
}
# The new side master faces left. Workshop still names the old right-facing
# frames 侧面朝右; only the phase suffix is reused. Playback then flips walk-right.
FACING = {"side_source": "left", "walk_left": "original", "walk_right": "horizontal-flip"}
RETAINED = (
    {"id": "front-skirt", "routes": ["walk/front-left", "walk/front-right"],
     "note": "正面迈步的裙摆比旧像素更完整，保持"},
    {"id": "back-left-sole", "route": "walk/back-left", "pixels_low": 26,
     "note": "背面左脚着地鞋底比背面母版低约 26 像素，保持"},
    {"id": "side-far-forward-sole", "route": "walk/side-far-forward", "pixels_low": 10,
     "note": "侧面远腿在前的鞋底比侧面母版低约 10 像素，保持"},
)
REST = {
    "向下行走": "full/E02", "向上行走": "q/back", "向左行走": "q/side", "向右行走": "q/side",
    "休闲": "full/E02", "工作": "work/04", "等待确认": "work/04",
}
SIDE_PHASE = (
    ("近腿在前", "walk/side-near-forward"),
    ("近腿半步", "walk/side-near-half"),
    ("远腿抬起", "walk/side-far-lift"),
    ("远腿半步", "walk/side-far-half"),
    ("远腿在前", "walk/side-far-forward"),
    ("远腿半步", "walk/side-far-half"),
    ("近腿抬起", "walk/side-near-lift"),
    ("近腿半步", "walk/side-near-half"),
)
# route, form, filename, sha256, bytes, optional alias filename
CATALOG = (
    ("full/E01", "q", "feiyu-q-e01.png", "2bd71069086883eee3f70d2790c5a713fc8255aee09f57b9b9b7daa3651a1057", 1501477),
    ("q-half/E01", "q-half", "feiyu-q-e01-half.png", "b58d962da1e774b693780088efd7b9f93633407086d5dc689ca633c4148592c3", 1364993),
    ("portrait/E01", "portrait", "feiyu-p-e01.png", "0ff33b953507775bb67385d0a45b5943eca3524b996132add2ba760c6bdf4dca", 5037308),
    ("portrait-half/E01", "portrait-half", "feiyu-p-e01-half.png", "daad97c73db9ed554ce3102bae917de9393d8bbbfb17ee01b06ea84b91c1e1aa", 2350476),
    ("full/E02", "q", "feiyu-q-e02.png", "07e6f31b72f52f04b656e067eda4d16470d68cd238d76367f351e6cf5ec299d7", 1462839, "feiyu-q-c01.png"),
    ("q-half/E02", "q-half", "feiyu-q-e02-half.png", "1aa6928a2d4378138721659db7ee01406207b9a7ff16271a28352e5276734d53", 1332245),
    ("portrait/E02", "portrait", "feiyu-p-e02.png", "e9a12df649d2fd48e185b1f691aab7ab9714c8567ab1835b73ece5833d36f542", 1523388, "feiyu-p-c01.png"),
    ("portrait-half/E02", "portrait-half", "feiyu-p-e02-half.png", "1e35b3b20a8a0331004103f4ae9360771bd3aca6a997e5226273db9b7eca9e86", 1213926),
    ("full/E03", "q", "feiyu-q-e03.png", "735069dae4fee8bea5fd37e8095f379268698c9df2a11e880686bab3022e38b5", 1284476),
    ("q-half/E03", "q-half", "feiyu-q-e03-half.png", "d00685092a80a9ca9f8a6a40ddc2d02fcb646dcc1f9a386c552f636eaa54f97e", 1221893),
    ("portrait/E03", "portrait", "feiyu-p-e03.png", "5695700f899409af9c320ed16c4853f22e3608503503b39cd5d73f901e98b8a2", 5157919),
    ("portrait-half/E03", "portrait-half", "feiyu-p-e03-half.png", "3c3a6706ee9c7413d19c650902b5414a78b3972059eb11a4f911dfc2aabc415a", 2419007),
    ("full/E04", "q", "feiyu-q-e04.png", "d0a82c72a5bef1079cf017969b7ebf031d8f6114a0224a64bf9d34092cce5d92", 1285721),
    ("q-half/E04", "q-half", "feiyu-q-e04-half.png", "f6571ded8c74a4d63bcead8ca3914259454976fc9a56309a045e31a42a4cab5f", 1223081),
    ("portrait/E04", "portrait", "feiyu-p-e04.png", "976a8197aa7b657a96df82ec6e745e86c4c614aad406ddf522d29e114d989cde", 5089831),
    ("portrait-half/E04", "portrait-half", "feiyu-p-e04-half.png", "57af7cdd3e0d2a5ae11e7c047b4ef51f063f8f7f18281725f0ee7d8453149b13", 2377893),
    ("full/E05", "q", "feiyu-q-e05.png", "5c4bc2c17e74e35719f345279bd3db194f6383b46065e7aad35956391b240837", 1286986),
    ("q-half/E05", "q-half", "feiyu-q-e05-half.png", "c585f52f865224e2c8ada8ebe7e61ba2bdf4f241b315808d392d06f42a58c370", 1224324),
    ("portrait/E05", "portrait", "feiyu-p-e05.png", "bbe72fee77b8d4007a488ff5f1b94d4685e0c630d44c7efc2142e5e441e2ae16", 3431636),
    ("portrait-half/E05", "portrait-half", "feiyu-p-e05-half.png", "dc7f1f5bffa5b378b56702f43b2018d6132bee991f77aeb787354c189dc83efa", 2368382),
    ("full/E06", "q", "feiyu-q-e06.png", "355a77e8520ee854378508e7e14b8611b285295ce32c493e3083a0e4e518951b", 1274912),
    ("q-half/E06", "q-half", "feiyu-q-e06-half.png", "ba99430d8a6e882089840e0a60efbb8376a27d65a7342a32484375a4feeab94d", 1212207),
    ("portrait/E06", "portrait", "feiyu-p-e06.png", "4b0231d5331b9dccbf3cb85137dac21c8712385cc458b149a2b69074094686ff", 5167680),
    ("portrait-half/E06", "portrait-half", "feiyu-p-e06-half.png", "5027b56a99d34691d5a3e390b0ed49b91076363e93c03f7b7e39a89a95c370d7", 2415580),
    ("full/E07", "q", "feiyu-q-e07.png", "64cacd264c2e9f73d22fb4073e65f4c455bb83fdd203f97ef2478839845fddf4", 1284679),
    ("q-half/E07", "q-half", "feiyu-q-e07-half.png", "b3531f9dbc9910f25c964af01acfde7c5264371c946ad0fd8c10228d06ba7626", 1221809),
    ("portrait/E07", "portrait", "feiyu-p-e07.png", "82ff5bae79fb055d87daaf8a9c7561e58b8668e2ad0e837c1681a5828f1ed28a", 3463481),
    ("portrait-half/E07", "portrait-half", "feiyu-p-e07-half.png", "726b061eae33b18361692d4b4861c437b0f1c83dfd8179d955967a5e73256057", 2373438),
    ("full/E08", "q", "feiyu-q-e08.png", "a019eecdf86ba47ec1f5b2cc8f664d9b31c9db26ce553a5d2f641095da71d361", 1279587),
    ("q-half/E08", "q-half", "feiyu-q-e08-half.png", "98e264e4f3b9525c2dc45758f634fadd719918f4bbbca38fea6833a54f0259d2", 1217546),
    ("portrait/E08", "portrait", "feiyu-p-e08.png", "6de7862b15c16fd196374b26c4ebff1ab5a09b6119ca4a0d091335457d470a08", 3559532),
    ("portrait-half/E08", "portrait-half", "feiyu-p-e08-half.png", "f1fec56b10e200a3b49e7fbc210be5a712bdb40007160f66daaeb845746f77ce", 2427166),
    ("q/side", "q", "feiyu-q-side.png", "547efb77f108e2e161d34e29c6a52b4b8b7fd27d2bdfb955818770533835fcd6", 1323523),
    ("q/back", "q", "feiyu-q-back.png", "a5936331f904df2236a88f253d7a4e0bc34e1311cb327b4f62b4b6cbbed42bb9", 1281913),
    ("eat/01", "q", "feiyu-q-eat-01.png", "dad2f1a55e43850645ec6a76d5de6c1ed103c4a09dd2b2a8726c8aac79b1b68a", 2609926),
    ("eat/02", "q", "feiyu-q-eat-02.png", "be72c5a3de58ac041f454d22344777e26e8bf062ffa22b8d00937790610f13f0", 2576178),
    ("eat/03", "q", "feiyu-q-eat-03.png", "5ad15f17653cba1a44b4eb303fda4f96c3775d7c166cf2ead98c5d30fce31b5c", 2575604),
    ("eat/04", "q", "feiyu-q-eat-04.png", "45eb5e756cc4b3ab2dc77646e81ae79c7bbb85bb7e65654f101a0bb30cadab72", 2490476),
    ("work/01", "q", "feiyu-q-work-01.png", "a7402cfab2dec98021ae947701ffd6db298147b094d5b5d3a2c50bb20a895038", 2724429),
    ("work/02", "q", "feiyu-q-work-02.png", "967f8245e9bf75436051cd5874de04bba976f91bd5737513dc293e49384f54da", 2720272),
    ("work/03", "q", "feiyu-q-work-03.png", "31e7fe278ab2daba9ae3a4f3c89527c29150eab4bdb40abadd72f6b39a7d536f", 2710872),
    ("work/04", "q", "feiyu-q-work-04.png", "3de585630d49f4102b62910b36760a571793071410c66fd045437c654b5252ed", 2821893),
    ("walk/front-left", "q", "feiyu-q-walk-front-left.png", "afb5a5851b75e49f846cf87aafb55b1e0dad1ced8abe129f176210dd9f3c3b42", 2453919),
    ("walk/front-right", "q", "feiyu-q-walk-front-right.png", "84880cdc7d65b550e4ae8f02c77bf5b4033da5ff0bfab50efdc8a136d5000581", 2550433),
    ("walk/back-left", "q", "feiyu-q-walk-back-left.png", "29ed47b538683cc13ae77364ca941b5eab00ce116d8cfd06e8092658a93c9d6b", 2164803),
    ("walk/back-right", "q", "feiyu-q-walk-back-right.png", "bc61e0a3a249480d3cb3c2e684b46b747f7ea087c668ec60f824b568b8b76b53", 2146780),
    ("walk/back-together", "q", "feiyu-q-walk-back-together.png", "75ded127332422378440c4c0ce9c8494277a55ad2de5a3d7b177715ee45a8087", 2149761),
    ("walk/side-near-forward", "q", "feiyu-q-walk-side-near-forward.png", "1c0c007a036a2472799c7e50ba50d48a640f49b0154000e8bc00190582eee05a", 2351156),
    ("walk/side-near-half", "q", "feiyu-q-walk-side-near-half.png", "8c9f1985446f2156c171abec6bb4f6615623a402b6692b3ae5944c8a0dee1c48", 3532139),
    ("walk/side-far-lift", "q", "feiyu-q-walk-side-far-lift.png", "4ab71e65946d8189db93035e305a160056d76f2f5272a4b6f40df22982851d01", 2398678),
    ("walk/side-far-half", "q", "feiyu-q-walk-side-far-half.png", "856d3a1f785ee64e0851916150bc5f4579dccf22d64bbb3f4fdb0ad1d7485301", 2305066),
    ("walk/side-far-forward", "q", "feiyu-q-walk-side-far-forward.png", "66d7cbe15255b752b8374fd4e7b0736b43b6f18c676df89da8b3bbf8568c73c1", 2338365),
    ("walk/side-near-lift", "q", "feiyu-q-walk-side-near-lift.png", "c43e13289e8516535d6a58c7436f0dbda07d83157274a59f84b6a56ca7348b11", 2361752),
)
SampleError = _support.SampleError
require = _support.require
png_info = _support.png_info
_regular_bytes = _support._regular_bytes
_synthetic_png = _support._synthetic_png
_write_new = _support._write_new
_json_object = _support._json_object
REPOSITORY = _support.REPOSITORY
FILENAME = re.compile(r"feiyu-[qp]-[a-z0-9-]+\.png\Z")
ROUTE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*(?:/[A-Za-z0-9-]+)?\Z")


def _workshop():
    avatar = Path(__file__).resolve().parents[1]
    if str(avatar) not in sys.path:
        sys.path.insert(0, str(avatar))
    import workshop
    return workshop


def _same(actual, expected):
    return json.dumps(actual, ensure_ascii=False, sort_keys=True) == json.dumps(
        expected, ensure_ascii=False, sort_keys=True)


def _asset(row):
    require(len(row) in (5, 6), "invalid catalog row")
    route, form, filename, digest, nbytes = row[:5]
    alias = (row[5],) if len(row) == 6 else ()
    require(isinstance(route, str) and ROUTE.fullmatch(route), "invalid catalog route")
    require(form in FORM_SIZE and form in SYNTHETIC_SIZE, "unknown catalog form")
    require(isinstance(filename, str) and FILENAME.fullmatch(filename), "invalid catalog filename")
    require(all(isinstance(name, str) and FILENAME.fullmatch(name) and name != filename for name in alias),
            "invalid catalog alias")
    require(isinstance(digest, str) and _support.SHA256.fullmatch(digest), "invalid catalog digest")
    require(type(nbytes) is int and nbytes > 0, "invalid catalog size")
    return {"route": route, "form": form, "filename": filename, "sha256": digest,
            "bytes": nbytes, "aliases": alias}


def load_catalog():
    """Return approved routes, including the front-view alias of Q E02."""
    try:
        assets = tuple(_asset(row) for row in CATALOG)
        routes, files, by_sha = {}, {}, {}
        for asset in assets:
            require(asset["route"] not in routes, "duplicate catalog route")
            routes[asset["route"]] = asset["sha256"]
            require(asset["sha256"] not in by_sha, "catalog routes must be distinct PNGs")
            by_sha[asset["sha256"]] = asset
            for name in (asset["filename"], *asset["aliases"]):
                require(name not in files, "duplicate catalog filename")
                files[name] = {"sha256": asset["sha256"], "bytes": asset["bytes"]}
        require(len(assets) == 53 and len(files) == 55, "expected 53 drawings and 55 filenames")
        neutral, portrait = files["feiyu-q-e02.png"], files["feiyu-p-e02.png"]
        require(neutral == files["feiyu-q-c01.png"] and neutral["sha256"] == Q_MASTER
                and routes["full/E02"] == Q_MASTER, "Q neutral no longer matches the accepted master")
        require(portrait == files["feiyu-p-c01.png"] and portrait["sha256"] == P_MASTER
                and routes["portrait/E02"] == P_MASTER, "portrait neutral no longer matches the accepted master")
        require(set(LABELS) == set(EXPRESSIONS), "expression labels drifted")
        for form in EXPRESSION_FORMS:
            require({f"{form}/{eid}" for eid in EXPRESSIONS} <= set(routes), "expression route missing")
        routes["q/front"] = routes["full/E02"]
        require(len(routes) == 54 and len(set(routes.values())) == 53, "front alias changed the inventory")
        for item in RETAINED:
            named = [item["route"]] if "route" in item else list(item["routes"])
            require(all(name in routes for name in named), "retained difference names an unknown route")
        return {"assets": assets, "by_sha": by_sha, "routes": routes, "files": files}
    except (KeyError, TypeError) as exc:
        raise SampleError("approved catalog is invalid") from exc


def _timing_bytes():
    path = REPOSITORY / "spikes/avatar/workshop.py"
    before = _regular_bytes(path, limit=1024 * 1024)
    require(sha256(before).hexdigest() == sha256(_regular_bytes(path, limit=1024 * 1024)).hexdigest(),
            "timing source changed during export")
    return before


def load_clips():
    """One workshop cycle per clip. Walk-right is the only mirrored clip."""
    try:
        workshop = _workshop()
        source = _timing_bytes()
        require(workshop.IDLE == "01_站立待机", "workshop idle frame changed")
        require(workshop.CLIP_TIMING_OVERRIDES[("DeepSeek", "休闲")] == (370, 360, 360, 3420),
                "DeepSeek eat timing changed")
        expected_side = tuple("侧面朝右_" + phase for phase, _route in SIDE_PHASE)
        require(workshop.SIDE == expected_side, "workshop side phase order changed")
        steps = {
            "正面_左脚在前": "walk/front-left", "01_站立待机": "full/E02", "正面_右脚在前": "walk/front-right",
            "背面_左脚在前": "walk/back-left", "背面_并腿过渡": "walk/back-together",
            "背面_右脚在前": "walk/back-right",
            "01_休闲": "eat/01", "02_休闲": "eat/02", "03_休闲": "eat/03", "04_休闲": "eat/04",
            "01_工作": "work/01", "02_工作": "work/02", "03_工作": "work/03", "04_等待确认": "work/04",
        }
        steps.update({"侧面朝右_" + phase: route for phase, route in SIDE_PHASE})
        catalog = load_catalog()
        clips = []
        seen = set()
        for title, frames, durations in workshop.CLIPS:
            require(title in REST and title not in seen, "unexpected workshop clip")
            seen.add(title)
            ms = workshop.CLIP_TIMING_OVERRIDES.get((CHARACTER, title), durations)
            require(tuple(ms) == tuple(durations) or title == "休闲", "unexpected timing override")
            require(len(ms) == len(frames) and all(type(item) is int and item >= 0 for item in ms),
                    "invalid clip duration")
            require(sum(item == 0 for item in ms) == (1 if title == "等待确认" else 0),
                    "only the wait clip may hold")
            # The packaged 256px side faces right, so the old player mirrors walk-left.
            # These drawings face left, and that mirror must not be applied again.
            old_mirror = title == "向左行走"
            mirror = title == "向右行走"
            require(mirror is not old_mirror if title in ("向左行走", "向右行走") else mirror is False,
                    "side mirror no longer matches the left-facing drawings")
            require(all(frame in steps and steps[frame] in catalog["routes"] for frame in frames),
                    "clip frame is not an approved route")
            clips.append({
                "name": title, "mirror": mirror, "rest": REST[title], "total_ms": sum(ms),
                "frames": [{"route": steps[frame], "source_step": frame, "duration_ms": item}
                           for frame, item in zip(frames, ms)],
            })
        by_name = {clip["name"]: clip for clip in clips}
        left, right = by_name["向左行走"], by_name["向右行走"]
        require(seen == set(REST) and len(clips) == 7, "workshop clip inventory changed")
        require(left["frames"] == right["frames"] and left["mirror"] is False and right["mirror"] is True
                and left["rest"] == right["rest"] == "q/side", "side walk pair changed")
        require(by_name["休闲"]["total_ms"] == 4510 and by_name["等待确认"]["total_ms"] == 0
                and by_name["工作"]["frames"][-1]["route"] == "work/03"
                and by_name["工作"]["rest"] == "work/04", "eat, work, or wait timing changed")
        require(all(clip["rest"] in catalog["routes"] for clip in clips), "clip rest is not an approved route")
        return clips, sha256(source).hexdigest()
    except (KeyError, TypeError) as exc:
        raise SampleError("workshop clip definition could not be exported") from exc


def _retained():
    rows = []
    for item in RETAINED:
        row = dict(item)
        if "routes" in row:
            row["routes"] = list(row["routes"])
        rows.append(row)
    return rows


def _recipe():
    catalog = load_catalog()
    clips, timing_sha = load_clips()
    aliases = {asset["filename"]: list(asset["aliases"]) for asset in catalog["assets"] if asset["aliases"]}
    provenance = {
        "timing_source": {"path": "spikes/avatar/workshop.py", "sha256": timing_sha,
                          "export": "CLIPS+CLIP_TIMING_OVERRIDES"},
        "semantic_routes": {route: catalog["by_sha"][digest]["filename"]
                            for route, digest in catalog["routes"].items()},
        "aliases": aliases,
        "art_visual_review_performed": False, "original_files_modified": False,
        "workshop_pack_modified": False, "audit_json_modified": False,
    }
    return catalog, clips, provenance


def _source_commit():
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPOSITORY, text=True, stderr=subprocess.PIPE, timeout=5).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise SampleError("source commit could not be identified") from exc
    require(re.fullmatch(r"[0-9a-f]{40}", commit), "invalid source commit")
    return commit


def _locate(roots, filename):
    hits = []
    for number, root in enumerate(roots, 1):
        candidate = root / filename
        if candidate.exists() or candidate.is_symlink():
            hits.append(candidate)
            require(len(hits) == 1, "registered filename must appear in exactly one asset root")
            require(candidate.parent == root, "asset lookup must stay in the asset root")
    require(len(hits) == 1, "registered filename must appear in exactly one asset root")
    return _regular_bytes(hits[0])


def _original_inputs(catalog, roots):
    files = []
    inputs = {}
    for filename in sorted(catalog["files"]):
        expected = catalog["files"][filename]
        data = _locate(roots, filename)
        digest = sha256(data).hexdigest()
        require(len(data) == expected["bytes"] and digest == expected["sha256"],
                "original differs from the approved identity")
        asset = catalog["by_sha"][digest]
        require(png_info(data) == FORM_SIZE[asset["form"]], "PNG dimensions differ from the approved form")
        inputs[digest] = data
        files.append({"filename": filename, "sha256": digest, "bytes": len(data)})
    require(len(inputs) == 53 and len(files) == 55, "original intake is not the approved inventory")
    return inputs, {"status": "verified", "roots_supplied": len(roots), "files_read": len(files),
                    "unique_sha256": len(inputs), "files": files}


def _manifest(kind, catalog, clips, provenance, assets):
    return {
        "schema": SCHEMA, "input_kind": kind, "source_commit": _source_commit(), "character": CHARACTER,
        "neutral": {"q": "full/E02", "portrait": "portrait/E02"},
        "expressions": {form: {eid: f"{form}/{eid}" for eid in EXPRESSIONS} for form in EXPRESSION_FORMS},
        "expression_labels": dict(LABELS), "facing": dict(FACING), "retained_differences": _retained(),
        "assets": assets, "clips": clips, "provenance": provenance,
    }


def prepare_sample(output, asset_roots=(), *, synthetic=False):
    """Create sample.json in a new external directory; leave no failed output."""
    require(type(synthetic) is bool and bool(synthetic) != bool(asset_roots),
            "choose exactly one of explicit asset roots or synthetic inputs")
    roots = _support._input_roots(asset_roots)
    destination = _support._output_path(output, roots)
    require(destination.parent.is_dir(), "output parent must be an existing directory")
    catalog, clips, provenance = _recipe()
    if synthetic:
        seeds = {digest: seed for seed, digest in enumerate(sorted(set(catalog["routes"].values())))}
        inputs = {digest: _synthetic_png(*SYNTHETIC_SIZE[catalog["by_sha"][digest]["form"]], seed)
                  for digest, seed in seeds.items()}
        for digest, data in inputs.items():
            require(png_info(data) == SYNTHETIC_SIZE[catalog["by_sha"][digest]["form"]],
                    "synthetic PNG dimensions differ")
            require(sha256(data).hexdigest() not in catalog["routes"].values(),
                    "synthetic input collided with an approved identity")
        provenance["input_verification"] = {"status": "synthetic", "original_files_read": 0,
                                             "generator": "rgba-geometric-v1"}
    else:
        inputs, provenance["input_verification"] = _original_inputs(catalog, roots)
    assets, images = {}, {}
    sizes = SYNTHETIC_SIZE if synthetic else FORM_SIZE
    for route, digest in catalog["routes"].items():
        if synthetic:
            data = inputs[digest]
            stored = sha256(data).hexdigest()
        else:
            data = inputs[digest]
            stored = digest
        form = catalog["by_sha"][digest]["form"]
        width, height = sizes[form]
        require(png_info(data) == (width, height), "PNG dimensions differ from the selected form")
        images[stored] = data
        assets[route] = {"path": f"images/{stored}.png", "sha256": stored, "bytes": len(data),
                         "width": width, "height": height}
    require(len(images) == 53 and assets["q/front"] == assets["full/E02"],
            "sample must contain 53 PNGs and the front alias")
    manifest = _manifest("synthetic" if synthetic else "original", catalog, clips, provenance, assets)
    created = False
    try:
        destination.mkdir(mode=0o700, exist_ok=False)
        created = True
        (destination / "images").mkdir(mode=0o700)
        for digest, data in images.items():
            _write_new(destination / "images" / (digest + ".png"), data)
        path = destination / "sample.json"
        _write_new(path, (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode())
        verify_sample(path)
        return path
    except (OSError, ValueError) as exc:
        if created:
            shutil.rmtree(destination)
        if isinstance(exc, SampleError):
            raise
        raise SampleError("the new private sample directory could not be created") from exc


def prepare_synthetic(output):
    return prepare_sample(output, synthetic=True)


def _verify_intake(receipt, catalog):
    expected = [{"filename": name, "sha256": item["sha256"], "bytes": item["bytes"]}
                for name, item in sorted(catalog["files"].items())]
    require(isinstance(receipt, dict) and set(receipt) == {
        "status", "roots_supplied", "files_read", "unique_sha256", "files"}
        and receipt["status"] == "verified" and type(receipt["roots_supplied"]) is int
        and receipt["roots_supplied"] > 0 and receipt["files_read"] == 55
        and receipt["unique_sha256"] == 53 and _same(receipt["files"], expected),
        "original sample requires the approved intake")


def verify_sample(sample_path):
    """Check identities, PNG data, routes, facing, and workshop timing."""
    path = Path(sample_path).expanduser()
    require(path.name == "sample.json" and not path.parent.is_symlink(),
            "sample.json must be in a direct sample directory")
    root = path.parent.resolve()
    require(not root.is_relative_to(REPOSITORY), "sample must be outside the repository")
    try:
        manifest = json.loads(_regular_bytes(path, limit=2 * 1024 * 1024), object_pairs_hook=_json_object)
        require(isinstance(manifest, dict) and set(manifest) == {
            "schema", "input_kind", "source_commit", "character", "neutral", "expressions",
            "expression_labels", "facing", "retained_differences", "assets", "clips", "provenance"}
            and manifest["schema"] == SCHEMA, "unknown or malformed sample schema")
        kind = manifest["input_kind"]
        require(kind in ("original", "synthetic"), "sample must declare original or synthetic inputs")
        require(isinstance(manifest["source_commit"], str)
                and re.fullmatch(r"[0-9a-f]{40}", manifest["source_commit"]), "invalid source commit")
        catalog, clips, provenance = _recipe()
        require(manifest["character"] == CHARACTER and _same(manifest["clips"], clips),
                "sample clips differ from the workshop definition")
        require(_same(manifest["neutral"], {"q": "full/E02", "portrait": "portrait/E02"})
                and _same(manifest["expressions"], {form: {eid: f"{form}/{eid}" for eid in EXPRESSIONS}
                                                    for form in EXPRESSION_FORMS})
                and _same(manifest["expression_labels"], LABELS)
                and _same(manifest["facing"], FACING)
                and _same(manifest["retained_differences"], _retained()),
                "sample identity, facing, or retained differences differ")
        actual = manifest["provenance"]
        require(isinstance(actual, dict) and set(actual) == set(provenance) | {"input_verification"}
                and all(_same(actual[key], value) for key, value in provenance.items()),
                "sample provenance differs from checked sources")
        if kind == "original":
            _verify_intake(actual["input_verification"], catalog)
        else:
            require(_same(actual["input_verification"], {"status": "synthetic", "original_files_read": 0,
                                                         "generator": "rgba-geometric-v1"}),
                    "synthetic receipt is missing")
        assets = manifest["assets"]
        require(isinstance(assets, dict) and set(assets) == set(catalog["routes"]),
                "sample route inventory differs")
        require({item.name for item in root.iterdir()} == {"sample.json", "images"},
                "unexpected or missing sample files")
        images = root / "images"
        require(not images.is_symlink() and images.is_dir(), "images must be a direct directory")
        sizes = SYNTHETIC_SIZE if kind == "synthetic" else FORM_SIZE
        checked, names = {}, set()
        approved = set(catalog["routes"].values())
        for route, entry in assets.items():
            require(isinstance(entry, dict) and set(entry) == {"path", "sha256", "bytes", "width", "height"},
                    "invalid asset entry")
            digest = entry["sha256"]
            require(isinstance(digest, str) and _support.SHA256.fullmatch(digest)
                    and entry["path"] == f"images/{digest}.png", "asset paths must be content-addressed PNGs")
            form = catalog["by_sha"][catalog["routes"][route]]["form"]
            require(all(type(entry[key]) is int and entry[key] > 0 for key in ("bytes", "width", "height"))
                    and (entry["width"], entry["height"]) == sizes[form],
                    "asset dimensions or byte count differ")
            if kind == "original":
                require(digest == catalog["routes"][route], "original identity differs from the approved catalog")
            else:
                require(digest not in approved, "synthetic input cannot use an approved identity")
            if digest not in checked:
                data = _regular_bytes(images / (digest + ".png"))
                require(sha256(data).hexdigest() == digest, "PNG SHA-256 mismatch")
                checked[digest] = (len(data), *png_info(data))
            require(checked[digest] == (entry["bytes"], *sizes[form]), "PNG size or dimensions mismatch")
            names.add(digest + ".png")
        require(len(checked) == 53 and assets["q/front"] == assets["full/E02"]
                and {item.name for item in images.iterdir()} == names,
                "expected 53 PNGs and the byte-identical front alias")
        return manifest
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, SampleError):
            raise
        raise SampleError("sample could not be read or parsed") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="Create a new private Feiyu sample directory")
    inputs = prepare.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--asset-root", type=Path, action="append", default=[])
    inputs.add_argument("--synthetic", action="store_true")
    prepare.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("verify", help="Verify a prepared Feiyu sample")
    verify.add_argument("sample", type=Path)
    args = parser.parse_args(argv)
    try:
        path = prepare_sample(args.output, args.asset_root, synthetic=args.synthetic) \
            if args.command == "prepare" else args.sample
        manifest = verify_sample(path)
        print(json.dumps({
            "status": "passed", "schema": SCHEMA, "input_kind": manifest["input_kind"],
            "source_commit": manifest["source_commit"], "routes": len(manifest["assets"]),
            "unique_pngs": len({item["sha256"] for item in manifest["assets"].values()}),
            "clips": len(manifest["clips"]), "side_source": manifest["facing"]["side_source"],
            "walk_right": manifest["facing"]["walk_right"], "manifest": "sample.json",
            "art_visual_review_performed": False,
        }, ensure_ascii=False))
        return 0
    except SampleError as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
