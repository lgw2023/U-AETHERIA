"""Build an offline presence comparison from trusted Studio compare exports."""
import argparse
import json
from pathlib import Path
import re

from player import WEB, module


def build(sources, output):
    models = []
    for source in sources:
        match = re.search(
            r'<script type="application/json" id="models">(.*?)</script>',
            source.read_text(encoding="utf-8"), re.S,
        )
        if not match:
            raise ValueError("missing Studio model data")
        batch = json.loads(match[1])
        if not isinstance(batch, list):
            raise ValueError("expected a model list")
        for model in batch:
            if not all(url.startswith("data:image/png;base64,") for url in model["textures"].values()):
                raise ValueError("expected embedded PNG textures")
            models.append(model)
    if not 1 <= len(models) <= 4:
        raise ValueError("choose one to four models")
    html = (WEB / "presence-review.html").read_text(encoding="utf-8")
    data = json.dumps(models, allow_nan=False, separators=(",", ":")).replace("<", r"\u003c")
    html = html.replace("@module@", module(WEB / "presence-review.mjs"))
    with output.open("x", encoding="utf-8") as handle:
        handle.write(html.replace("@models@", data))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("sources", type=Path, nargs="+")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    build(args.sources, args.out)
