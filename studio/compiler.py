"""Shared recipe compiler used by the CLI and the loopback workshop."""
from contextlib import contextmanager
import fcntl
from pathlib import Path
import os
import tempfile

import numpy as np
from PIL import Image

from .io import Sources, decode_sidecar, digest, json_bytes, png_bytes
from .pose import draw, physics_pose
from .recipe import require, validate


def crop(part, recipe, sources):
    bitmap, (sx, sy) = sources.bitmap(part["source"])
    if "bounds" in part:
        bounds = tuple(part["bounds"])
    else:
        x, y, right, bottom = bitmap.getbbox(alpha_only=True) or (0, 0, 0, 0)
        bounds = (x + sx, y + sy, right + sx, bottom + sy)
    x, y, right, bottom = bounds
    width, height = recipe["canvas"]["size"]
    require(0 <= sx <= x < right <= min(width, sx + bitmap.width)
            and 0 <= sy <= y < bottom <= min(height, sy + bitmap.height),
            f"crop registration outside source or canvas: {part['id']}")
    return bounds, np.array(bitmap.crop((x - sx, y - sy, right - sx, bottom - sy)))


def mesh(bounds, counts):
    x, y, right, bottom = bounds
    columns, rows = counts
    vertices = [[round(x + (right - x) * i / (columns - 1), 8),
                 round(y + (bottom - y) * j / (rows - 1), 8)]
                for j in range(rows) for i in range(columns)]
    triangles = []
    for j in range(rows - 1):
        for i in range(columns - 1):
            a = j * columns + i
            triangles.extend(([a, a + 1, a + columns],
                              [a + 1, a + columns + 1, a + columns]))
    return {"grid": counts, "vertices": vertices, "triangles": triangles}


def compile_layers(recipe, sources, reference):
    width, height = recipe["canvas"]["size"]
    owner = np.zeros((height, width), dtype=np.uint16)
    layers, textures = [], {}
    ordered = sorted(recipe["parts"], key=lambda part: part["z"])
    for index, part in reversed(list(enumerate(ordered, 1))):
        bounds, rgba = crop(part, recipe, sources)
        x, y, right, bottom = bounds
        span = np.s_[y:bottom, x:right]
        occupied = rgba[:, :, 3] > 0
        mode = part["ownership"]
        if mode == "allocate":
            occupied &= (owner[span] == 0) & (reference[span][:, :, 3] > 0)
            rgba = np.where(occupied[:, :, None], reference[span], 0)
        if mode != "hidden":
            require(not np.any(occupied & (owner[span] != 0)), f"duplicate visible ownership: {part['id']}")
            owner[span][occupied] = index
        require(np.any(occupied) or mode == "allocate", f"empty source alpha: {part['id']}")
        pivot = part.get("pivot", recipe["joints"][part["parent"]]["pivot"])
        counts = part.get("mesh", [max(2, min(64, (extent + 31) // 32 + 1))
                                    for extent in (right - x, bottom - y)])
        layer = dict(part, bounds=list(bounds), pivot_point=recipe["anchors"][pivot]["point"],
                     geometry=mesh(bounds, counts), occupied_pixels=int(occupied.sum()),
                     pivot_candidate={"point": [(x + right) / 2, (y + bottom) / 2],
                                      "status": "inferred"},
                     texture=f"layers/{part['id']}.png")
        textures[part["id"]] = Image.fromarray(rgba)
        layers.append(layer)
    return list(reversed(layers)), textures, owner


def different(a, b):
    return np.any(a != b, axis=2)


def capability_result(kind, changed, layers):
    active = [p for p in layers if p["id"] in changed and p["occupied_pixels"]]
    by_kind = {
        "head": {"head", "hair", "skin"}, "gaze": {"iris"},
        "blink": {"lid"}, "breath": {"torso", "clothing"},
        "lip_sync": {"mouth"}, "physics": {"hair", "clothing", "accessory"},
        "expression": {"lid", "brow", "mouth", "overlay"},
        "action": {"torso", "head", "limb", "foot", "accessory"},
        "embodied": {"limb", "foot"}
    }
    affected = {p["side"] for p in active if p["semantic"] in by_kind[kind]}
    return bool(affected) and (kind not in ("gaze", "blink") or {"left", "right"} <= affected)


def compile_recipe(recipe, source_root):
    order = validate(recipe)
    sources = Sources(Path(source_root), recipe["sources"])
    for name in sorted(recipe["sources"]):
        sources.data(name)
    reference = None
    if "reference" in recipe:
        image, offset = sources.bitmap(recipe["reference"])
        require(offset == (0, 0) and image.size == tuple(recipe["canvas"]["size"]), "reference registration")
        reference = np.array(image)
    layers, textures, ownership = compile_layers(recipe, sources, reference)
    neutral, _ = draw(recipe, order, layers, textures, {})
    neutral = np.array(neutral)
    transparent = neutral[:, :, 3] == 0
    if "transparent_rgb" in recipe:
        data = sources.data(recipe["transparent_rgb"])
        sidecar = decode_sidecar(data, int(transparent.sum()) * 3)
        neutral[transparent, :3] = np.frombuffer(sidecar, dtype=np.uint8).reshape(-1, 3)
    elif reference is not None:
        neutral[transparent, :3] = reference[transparent, :3]
    comparison = None
    files = {layer["texture"]: png_bytes(textures[layer["id"]]) for layer in layers}
    files["neutral.png"] = png_bytes(Image.fromarray(neutral))
    files["ownership.png"] = png_bytes(Image.fromarray(ownership))
    if reference is not None:
        delta = different(neutral, reference)
        comparison = {"rgba_different": int(delta.sum()), "alpha_different":
                      int((neutral[:, :, 3] != reference[:, :, 3]).sum()),
                      "unowned_reference": int(((reference[:, :, 3] > 0) & (ownership == 0)).sum())}
        files["reference.png"] = png_bytes(Image.fromarray(reference))
        heat = np.zeros_like(neutral)
        heat[delta] = (255, 77, 95, 255)
        files["diff.png"] = png_bytes(Image.fromarray(heat))
        require(not comparison["rgba_different"], f"reference pixel gate failed: {comparison}")
    actions = {}
    for name, action in sorted(recipe["actions"].items()):
        kind = action["kind"]
        values = physics_pose(recipe, action["probe"]) if kind == "physics" else action["probe"]
        frame, affected = draw(recipe, order, layers, textures, values)
        visible = np.array(frame)
        base = neutral.copy()
        base[transparent] = 0
        visible[visible[:, :, 3] == 0] = 0
        changed_pixels = int(different(visible, base).sum())
        verified = changed_pixels > 0 and capability_result(kind, affected, layers)
        if kind == "physics":
            direct, _ = draw(recipe, order, layers, textures, action["probe"])
            direct_rgba = np.array(direct)
            direct_rgba[direct_rgba[:, :, 3] == 0] = 0
            verified = verified and bool(different(visible, direct_rgba).any())
        if kind == "embodied":
            verified = False  # Exposure is reserved for a tested host/locomotion adapter.
        actions[name] = {"kind": kind, "changed_pixels": changed_pixels,
                         "affected_parts": affected, "verified": verified}
        if verified:
            files[f"poses/{name}.png"] = png_bytes(frame)
    capabilities = sorted({a["kind"] for a in actions.values() if a["verified"]})
    require(set(recipe["declared_capabilities"]) <= set(capabilities), "unverified declared capability")
    report = dict(canvas=recipe["canvas"]["size"], comparison=comparison, actions=actions,
                  proven_capabilities=capabilities, neutral_rgba_sha256=digest(neutral.tobytes()),
                  visible_parts=sum(p["ownership"] != "hidden" and p["occupied_pixels"] > 0 for p in layers),
                  owned_pixels=int((ownership > 0).sum()), layers=len(layers),
                  inferred_crops=sum("bounds" not in p for p in recipe["parts"]),
                  inferred_meshes=sum("mesh" not in p for p in recipe["parts"]),
                  warnings=[f"{p['id']}: no visible allocation" for p in layers if not p["occupied_pixels"]]
                  + ([] if reference is not None else ["Independent neutral reference absent"]),
                  source_inventory=recipe["sources"])
    files["recipe.json"] = json_bytes(recipe)
    files["geometry.json"] = json_bytes({"parts": layers, "joint_order": order})
    files["report.json"] = json_bytes(report)
    manifest = {
        "schema_version": 1,
        **{key: recipe[key] for key in ("character_id", "body_form_id", "outfit_id", "package_id", "package_version")},
        "distribution": "redistributable" if all(s["distribution"] == "redistributable"
                                                for s in recipe["sources"].values()) else "private",
        "files": {name: {"bytes": len(data), "sha256": digest(data)} for name, data in sorted(files.items())},
        "renderer_mappings": recipe["renderer_mappings"],
    }
    files["manifest.json"] = json_bytes(manifest)
    return files


def sync(path):
    with path.open("rb") as entry:
        os.fsync(entry.fileno())


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def publication_lock(dest):
    with (dest / ".publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def publish(files, dest, *, before_switch=None):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    key = digest(files["manifest.json"])
    target = dest / key
    with publication_lock(dest), tempfile.TemporaryDirectory(prefix=".stage-", dir=dest) as root:
        temp = Path(root)
        stage = temp / "package"
        stage.mkdir()
        for name, data in files.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            sync(path)
        for directory, _, _ in os.walk(stage, topdown=False):
            sync_directory(directory)
        if not target.exists():
            os.rename(stage, target)
            sync_directory(dest)
        require(target.is_dir() and not target.is_symlink()
                and {str(p.relative_to(target)) for p in target.rglob("*") if p.is_file()} == set(files),
                "published package file list damaged")
        for name, data in files.items():
            path = target / name
            require(not path.is_symlink() and path.resolve().is_relative_to(target.resolve())
                    and path.read_bytes() == data, f"published package damaged: {name}")
        if before_switch:
            before_switch()
        link = temp / "current"
        link.symlink_to(key, target_is_directory=True)
        os.replace(link, dest / "current")
        sync_directory(dest)
    return target
