"""Bundle the real Studio modules and cut textures locally. No full-frame fallback."""

import base64
import json
from pathlib import Path

from studio.io import read_json, digest
from studio.recipe import require
from .rig import ROOT, HERE, REGIONS


def url(mime, raw):
    return "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")


def build(package, target):
    manifest = read_json((package / "manifest.json").read_bytes())

    def load(name):
        raw = (package / name).read_bytes()
        require(digest(raw) == manifest["files"][name]["sha256"], name + " changed")
        return raw

    web = ROOT / "web"
    mesh = url("text/javascript", (web / "mesh.mjs").read_bytes())

    def module(p):
        return url(
            "text/javascript", p.read_text().replace("./mesh.mjs", mesh).encode()
        )

    recipe = read_json(load("recipe.json"))
    geometry = read_json(load("geometry.json"))
    data = dict(
        recipe=recipe,
        geometry=geometry,
        labels={p[0]: p[1] for p in REGIONS},
        textures={
            p["id"]: url("image/png", load(p["texture"])) for p in geometry["parts"]
        },
    )
    text = (
        (HERE / "review.html")
        .read_text()
        .replace("__POSE__", module(web / "pose-runtime.mjs"))
        .replace("__GL__", module(web / "webgl-adapter.mjs"))
        .replace("__MOTION__", module(HERE / "motion.mjs"))
    )
    require(
        not target.resolve().is_relative_to(ROOT), "private file outside Studio only"
    )
    with target.open("x", encoding="utf-8") as f:
        f.write(
            text.replace(
                "__MODEL__",
                json.dumps(data, separators=(",", ":")).replace("<", r"\u003c"),
            )
        )


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1])
    build(root / "packages/current", root / "Feiyu.html")
