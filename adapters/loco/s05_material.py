"""Re-evaluate S05 failed native seam poses using the existing registered paint."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from loco2.assets import ROOT, FrozenS05, read
from tools import material_trial
from tools.probe import groups


def evaluate(destination):
    destination.mkdir(parents=True, exist_ok=False, mode=0o700)
    rig = FrozenS05()
    cases = [row for row in read(ROOT / "evidence/probes/rejected-seams.json")
             if row["key"].startswith("S05-")]
    material_trial.OUT = destination
    donor, provenance = material_trial.donor(rig)
    report = []
    for row in cases:
        pose = rig.pose(row["chains"])
        native = rig.scene.stack(pose)
        paint = rig.scene.stack(pose, all_hidden_material=True)
        normal = rig.lower(native)
        full = rig.lower(paint)
        before, mask_before = rig.topology.audit(native, normal, pose)
        after, mask_after = rig.topology.audit(paint, full, pose)
        patched_parts = [material_trial.underlay(rig, donor, row["chains"]), *native]
        patched = rig.lower(patched_parts)
        patch_topology, patch_mask = rig.topology.audit(patched_parts, patched, pose)
        assert before["structural"] == row["topology"]["structural"]
        panel = Image.new("RGB", (720, 400), "#e9e0d4")
        x0, y0, x1, y1 = row["review_rect_xyxy"]
        bx, by, *_ = rig.verify.LOWER
        box = (x0-bx, y0-by, x1-bx, y1-by)
        sections = [("Frozen path", normal), ("Registered paint enabled", full), ("G03 trial", patched)]
        sections += [(label, rig.lower(native, names)) for label, names in groups(rig).items()
                     if label in ("rear hem", "near leg and boot", "far leg and boot")]
        for index, (label, image) in enumerate(sections):
            crop = Image.fromarray(image).crop(box)
            crop = rig.verify.matte(crop, "#e9e0d4").resize((160, 160), Image.Resampling.NEAREST)
            x, y = index % 3 * 240, index // 3 * 200
            panel.paste(crop, (x, y + 18))
            ImageDraw.Draw(panel).text((x + 4, y + 3), label, fill="black")
        panel.save(destination / (row["key"] + ".png"))
        report.append(dict(case=row["key"], region=row["review_rect_xyxy"], before=before, after=after,
                           structural_gap_pixels_filled=int((mask_before & ~mask_after).sum()),
                           g03_trial_topology=patch_topology,
                           g03_trial_gap_pixels_filled=int((mask_before & ~patch_mask).sum()),
                           g03_trial_pixels_changed_outside_original_gap=int(np.count_nonzero(
                               np.any(normal != patched, axis=2) & ~mask_before)),
                           changed_solid_pixels=int(np.count_nonzero((normal[..., 3] >= 128) !=
                                                                     (full[..., 3] >= 128))),
                           opacity_changed_layers=[part.name for part, other in zip(native, paint, strict=True)
                                                   if part.visible != other.visible],
                           boundary=row["boundary_layer_solid_pixels_in_margin"]))
    (destination / "report.json").write_text(json.dumps(dict(cases=report, private_material_provenance=provenance), indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    evaluate(parser.parse_args().destination)
