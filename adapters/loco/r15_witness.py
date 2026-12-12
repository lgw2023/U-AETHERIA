"""Produce the R15 Studio-only multiview atlas and actual animated frames."""

import argparse
from functools import partial
from pathlib import Path

from PIL import Image

from . import r14_witness
from .r15_assets import RECIPE, build
from .r14_assets import load_json

DENSE_RANGES = ((15, 31.25), (60, 78.75), (55, 81.25), (47.5, 71.25), (75, 90))


def export_assets(rig, chart, out):
    r14_witness.export_contract(rig, chart, out)
    contract = load_json(out / "contract.json")
    contract["recipe"] = RECIPE.name
    contract["visualYaw"] = chart["visualYaw"]
    contract["regionalViews"] = chart["regionalViews"]
    contract["headReference"] = chart["headReference"]
    contract["headSurfaceMaterials"] = {}
    for art, materials in rig.head_surface_materials.items():
        per_view = {}
        for name, rgba in materials.items():
            image = Image.fromarray(rgba)
            bounds = image.getbbox()
            if bounds:
                texture = f"{art}-surface-{name}.png"
                image.crop(bounds).save(out / texture)
                per_view[name] = dict(texture=texture, originalBounds=bounds,
                                      donors=rig.head_surface_donors[name] if art == "E02" else [art])
            else:
                per_view[name] = dict(texture=None, reason="occluded in source art")
        contract["headSurfaceMaterials"][art] = per_view
    r14_witness.save_json(out / "contract.json", contract)


def parse_reference():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--head-reference", type=Path)
    args, remaining = parser.parse_known_args()
    if args.head_reference is None and not any(flag in remaining for flag in ("-h", "--help")):
        parser.error("--head-reference must point to the preserved Gemini PNG")
    return partial(build, head_reference=args.head_reference), remaining


def main():
    builder, remaining = parse_reference()
    dense = {quarter / 4 for start, stop in DENSE_RANGES
             for quarter in range(round(4 * start), round(4 * stop) + 1)}
    r14_witness.main(builder, export_assets, dense, remaining)


if __name__ == "__main__":
    main()
