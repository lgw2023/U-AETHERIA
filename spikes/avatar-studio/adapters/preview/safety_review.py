"""Generate a local, self-contained review from trusted Studio model exports."""
import argparse
import hashlib
import json
from pathlib import Path
import re

from player import WEB, module


def load_models(sources, profiles):
    items = []
    ids = set()
    for path in sources:
        found = re.search(
            r'<script type="application/json" id="models">(.*?)</script>',
            path.read_text(encoding="utf-8"), re.S,
        )
        if not found:
            raise ValueError("missing model data")
        for model in json.loads(found[1]):
            name = model["id"]
            if name in ids:
                raise ValueError("duplicate model " + name)
            ids.add(name)
            if not all(url.startswith("data:image/png;base64,") for url in model["textures"].values()):
                raise ValueError("expected embedded textures")
            profile = profiles.get(name)
            if profile is not None:
                for key in ("recipeHash", "manifest"):
                    if not model.get(key) or model[key] != profile.get(key):
                        raise ValueError("profile does not match " + name + " " + key)
            items.append(dict(model=model, profile=profile or {}))
    if not 1 <= len(items) <= 8 or set(profiles) - ids:
        raise ValueError("expected 1–8 models and matching profile names")
    return items


def build(sources, profiles, output):
    items = load_models(sources, profiles)
    html = (WEB / "safety-review.html").read_text(encoding="utf-8")
    script = module(WEB / "safety-review.mjs")
    for item in items:
        digest = hashlib.sha256(script.encode())
        digest.update(json.dumps(item, sort_keys=True, allow_nan=False).encode())
        item["inputHash"] = digest.hexdigest()
    data = json.dumps(items, allow_nan=False, separators=(",", ":")).replace("<", r"\u003c")
    with output.open("x", encoding="utf-8") as handle:
        handle.write(html.replace("@code@", script).replace("@items@", data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exports", type=Path, nargs="+")
    parser.add_argument("--profiles", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(args.exports, json.loads(args.profiles.read_text()) if args.profiles else {}, args.out)
