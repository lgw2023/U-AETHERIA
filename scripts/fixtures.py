"""Build the two original synthetic fixture inputs and review recipes."""
from pathlib import Path
from shutil import copyfile
import argparse

from PIL import Image, ImageDraw

from studio.io import digest, json_bytes, png_bytes, read_json


def new_recipe(character, body, size):
    return dict(schema_version=1, character_id=character, body_form_id=body, outfit_id="default",
                package_id=f"{character}.{body}", package_version="1.0.0",
                canvas=dict(size=size, origin="top-left", axes="right-down", units="source-pixel",
                            anatomy="character", rgba="straight-rgba8"),
                sources={}, anchors={}, joints={}, parts=[], parameters={}, actions={},
                declared_capabilities=[], renderer_mappings={})


def source(path, offset=(0, 0), *, distribution="redistributable", origin="Original Studio synthetic fixture"):
    return dict(file=path.name, sha256=digest(path.read_bytes()), author="U-AETHERIA / local research",
                origin=origin, license="CC0-1.0" if distribution == "redistributable" else "local project review",
                distribution=distribution, status="frozen", offset=list(offset))


def joint(recipe, name, parent, pivot, point):
    recipe["anchors"][pivot] = dict(point=point, status="confirmed")
    recipe["joints"][name] = dict(parent=parent, pivot=pivot)


def part(recipe, name, semantic, parent, side="center", ownership="allocate", **extra):
    descriptor = dict(id=name, source=name, semantic=semantic, side=side, status="confirmed",
                      neutral_opacity=int(ownership != "hidden"), parent=parent,
                      ownership=ownership, weights={parent: 1}, z=len(recipe["parts"]), **extra)
    if ownership == "hidden":
        descriptor["hidden_source"] = "authored"
    recipe["parts"].append(descriptor)


def parameter(recipe, name, effects, low=-1, high=1):
    recipe["parameters"][name] = {"range": [low, high], "effects": [
        {"target": target, "channel": channel, "gain": gain} for target, channel, gain in effects]}


def action(recipe, name, kind, **probe):
    recipe["actions"][name] = dict(kind=kind, probe=probe)
    if kind not in recipe["declared_capabilities"]:
        recipe["declared_capabilities"].append(kind)


def save(root, recipe, reference):
    path = root / "reference.png"
    path.write_bytes(png_bytes(reference))
    recipe["sources"]["reference"] = source(path)
    recipe["reference"] = "reference"
    (root / "recipe.json").write_bytes(json_bytes(recipe))


def wide(root, spike):
    root.mkdir(parents=True, exist_ok=True)
    recipe = new_recipe("wide-fixture", "broad-chibi", [216, 96])
    joint(recipe, "root", None, "torsoPivot", [107, 64])
    joint(recipe, "head", "root", "neckPivot", [98, 62])
    old = read_json((spike / "recipes/WideFixture.json").read_bytes())
    specs = [("WideBody", "torso", "root", "center"), ("RoundHead", "head", "head", "center"),
             ("SightL", "iris", "head", "left"), ("SightR", "iris", "head", "right")]
    reference = Image.new("RGBA", (216, 96))
    for name, semantic, parent, side in specs:
        path = root / f"{name}.png"
        old_source = old["sources"][name]
        copyfile(spike / "inputs/registered" / old_source["file"], path)
        assert digest(path.read_bytes()) == old_source["sha256"]
        recipe["sources"][name] = dict(
            source(path, old_source["offset"], origin="Qiguang C03 Spike R01 original WideFixture"),
            distribution="conditional", license="U-AETHERIA synthetic R01 review distribution",
        )
        with Image.open(path) as image:
            reference.alpha_composite(image, tuple(old_source["offset"]))
        part(recipe, name, semantic, parent, side)
    parameter(recipe, "turn", [("head", "rotate", 7)])
    for iris in (p for p in recipe["parts"] if p["semantic"] == "iris"):
        definition = recipe["sources"][iris["source"]]
        x, y = definition["offset"]
        with Image.open(root / definition["file"]) as image:
            w, h = image.size
        iris["gaze_bounds"] = [x - 3, y - 1, x + w + 3, y + h + 1]
    parameter(recipe, "gaze", [("SightL", "x", 2), ("SightR", "x", 2)])
    action(recipe, "head-tilt", "head", turn=1)
    action(recipe, "look-left", "gaze", gaze=1)
    save(root, recipe, reference)


def tall(root):
    root.mkdir(parents=True, exist_ok=True)
    size = (132, 316)
    recipe = new_recipe("tall-fixture", "elongated", list(size))
    joint(recipe, "root", None, "pelvisPivot", [66, 188])
    joint(recipe, "head", "root", "neckPivot", [65, 102])
    joint(recipe, "pendant", "head", "pendantPivot", [102, 58])
    reference = Image.new("RGBA", size)
    shapes = [
        ("coat", "torso", "root", "center", "polygon", [(50, 89), (82, 89), (111, 284), (24, 284)], "#288c8a"),
        ("face", "head", "head", "center", "ellipse", (30, 16, 103, 106), "#f1bd81"),
        ("white-r", "sclera", "head", "right", "ellipse", (41, 53, 60, 70), "#fdf2d3"),
        ("white-l", "sclera", "head", "left", "ellipse", (71, 53, 90, 70), "#fdf2d3"),
        ("iris-r", "iris", "head", "right", "ellipse", (47, 55, 54, 68), "#18415e"),
        ("iris-l", "iris", "head", "left", "ellipse", (77, 55, 84, 68), "#18415e"),
        ("chain", "accessory", "pendant", "center", "polygon", [(100, 54), (104, 54), (115, 110), (103, 115)], "#fec768"),
        ("lid-r", "lid", "head", "right", "rectangle", (40, 52, 61, 71), "#f1bd81"),
        ("lid-l", "lid", "head", "left", "rectangle", (70, 52, 91, 71), "#f1bd81"),
    ]
    for name, semantic, parent, side, shape, points, color in shapes:
        image = Image.new("RGBA", size)
        draw = ImageDraw.Draw(image)
        getattr(draw, shape)(points, fill=color)
        ownership = "hidden" if semantic == "lid" else "allocate"
        if ownership == "hidden":
            x, y, right, bottom = points
            draw.line((x + 2, y + 11, right - 2, y + 11), fill="#18415e", width=2)
        else:
            reference.alpha_composite(image)
        path = root / f"{name}.png"
        path.write_bytes(png_bytes(image))
        recipe["sources"][name] = source(path)
        part(recipe, name, semantic, parent, side, ownership)
    recipe["parts"][1]["weights"] = {"head": 0.9, "root": 0.1}
    parameter(recipe, "turn", [("head", "rotate", 4)])
    parameter(recipe, "gaze", [("iris-l", "x", 3), ("iris-r", "x", 3)])
    parameter(recipe, "blink", [("lid-l", "opacity", 1), ("lid-r", "opacity", 1)], 0)
    parameter(recipe, "breath", [("coat", "scale_x", 0.035)])
    parameter(recipe, "swing", [("pendant", "rotate", 9)])
    recipe["physics"] = [dict(driver="turn", output="swing", frequency_hz=3, damping=0.6)]
    for name, kind, probe in [
        ("head-tilt", "head", {"turn": 1}), ("look-left", "gaze", {"gaze": 1}),
        ("blink", "blink", {"blink": 1}), ("breathe", "breath", {"breath": 1}),
        ("pendant-response", "physics", {"turn": 1}),
    ]:
        action(recipe, name, kind, **probe)
    for side, suffix in (("left", "l"), ("right", "r")):
        parameter(recipe, f"blink-{side}", [(f"lid-{suffix}", "opacity", 1)], 0)
        parameter(recipe, f"gaze-{side}", [(f"iris-{suffix}", "x", 3)])
        for kind in ("blink", "gaze"):
            name = f"{kind}-{side}"
            recipe["actions"][name] = dict(kind=kind, side=side, probe={name: 1})
    save(root, recipe, reference)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--spike", type=Path)
    args = parser.parse_args()
    if args.spike:
        wide(Path("fixtures/wide"), args.spike)
    tall(Path("fixtures/tall"))
