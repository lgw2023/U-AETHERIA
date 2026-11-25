"""Resolve the selected character's local workshop clips and expression board."""

from hashlib import sha256
import json
import logging
from pathlib import PurePosixPath

from assets import Invalid, member
from portraits import PACK

INDEX = "来源与授权/精选素材清单.json"
INDEX_HASH = "fe9d6b828c9955d1e6fbfbfd0636fc30553598397178183ecb04a3a02e99644f"
SIDE = tuple("侧面朝右_" + step for step in (
    "近腿在前", "近腿半步", "远腿抬起", "远腿半步", "远腿在前", "远腿半步", "近腿抬起", "近腿半步"
))
IDLE = "01_站立待机"
# Each clip runs once. A zero duration holds the final pose until the user switches.
CLIPS = (
    ("向下行走", ("正面_左脚在前", IDLE, "正面_右脚在前", IDLE), (180,) * 4),
    ("向上行走", ("背面_左脚在前", "背面_并腿过渡", "背面_右脚在前", "背面_并腿过渡"), (180,) * 4),
    ("向右行走", SIDE, (150,) * 8),
    ("向左行走", SIDE, (150,) * 8),
    ("休闲", ("01_休闲", "02_休闲", "03_休闲", "04_休闲"), (390, 390, 390, 3390)),
    ("工作", ("01_工作", "02_工作", "03_工作"), (360,) * 3),
    ("等待确认", ("04_等待确认",), (0,)),
)
# The recorded DeepSeek demo establishes timing only for this character's clip.
CLIP_TIMING_OVERRIDES = {("DeepSeek", "休闲"): (370, 360, 360, 3420)}


def read_workshop(name, root=PACK):
    """Pin the inventory first, then serve only the verified bytes for this appearance."""
    try:
        with member(root, INDEX) as stream:
            raw = stream.read()
    except FileNotFoundError:
        return {}, {}
    except (Invalid, OSError) as exc:
        logging.warning("Workshop inventory is unavailable: %s", exc)
        return {}, {}
    if sha256(raw).hexdigest() != INDEX_HASH:
        logging.warning("Workshop inventory digest mismatch, using the base portrait")
        return {}, {}

    assets, frames = {}, {}
    options = {"clips": [], "expressions": []}
    for record in json.loads(raw)["records"]:
        kind = record["set"]
        if record["models"] != [name] or kind not in ("工坊动作帧", "表情板"):
            continue
        try:
            with member(root, record["path"]) as stream:
                data = stream.read()
        except FileNotFoundError:
            continue
        except (Invalid, OSError) as exc:
            logging.warning("Ignoring unsafe workshop asset %s: %s", record["path"], exc)
            continue
        if sha256(data).hexdigest() != record["sha256"]:
            logging.warning("Ignoring workshop asset with mismatched digest: %s", record["path"])
            continue
        if kind == "表情板":
            options["expressions"] = record["expressions"]
            if name == "DeepSeek":
                options["expression_crop"] = [16, 82, 468, 552]
            assets["workshop/expressions"] = (data, "image/jpeg")
        else:
            route = "workshop/frame-" + record["sha256"]
            frames[PurePosixPath(record["path"]).stem] = route
            assets[route] = (data, "image/png")
    for title, steps, durations in CLIPS:
        if all(step in frames for step in steps):
            options["clips"].append({
                "name": title, "frames": [frames[step] for step in steps],
                "ms": CLIP_TIMING_OVERRIDES.get((name, title), durations),
                "mirror": title == "向左行走",
            })
    transition = frames.get("背面_并腿过渡")
    if name == "DeepSeek" and transition:
        # The audited 256px rear transition ends at y=230, adjacent soles at 249/251.
        options["frame_drop_fraction"] = {transition: 20 / 256}
    return options, assets
