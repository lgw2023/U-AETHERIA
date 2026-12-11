"""Measure the middle art independently of the planner's registered contacts."""

import argparse
from hashlib import sha256
from math import hypot
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .r14_assets import ART_IDS, CONTRACT, load_json
from .r14_witness import save_json
from .turn import TurnProfile, rotate
from .turn_witness import PROFILE


def silhouette(path):
    image = Image.open(path)
    pixels = np.asarray(image)
    n, _, stats, _ = cv2.connectedComponentsWithStats(
        (pixels[..., 3] >= 128).astype(np.uint8)
    )
    if n != 2:
        raise ValueError("Expected one connected A128 source subject")
    main = tuple(map(int, stats[1]))
    return dict(
        size=image.size,
        mode=image.mode,
        bytes=path.stat().st_size,
        sha256=sha256(path.read_bytes()).hexdigest(),
        rgbaSha256=sha256(image.tobytes()).hexdigest(),
        a128Bounds=[main[0], main[1], main[0] + main[2], main[1] + main[3]],
        a128Height=main[3],
        a128Pixels=main[4],
    )


def local_landmark(contract, view, point):
    registration = contract["views"][view]
    return (
        (np.array(contract["landmarks"][view][point]) - registration["anchor"])
        * 1240
        / registration["height"]
    )


def yaw_diagnosis(contract, names):
    a, m, b = (
        np.array([local_landmark(contract, name, p)[0] for p in names])
        for name in ART_IDS
    )
    candidates = np.linspace(0, 90, 901)
    theta = np.radians(candidates)
    errors = m - np.cos(theta[:, None]) * a - np.sin(theta[:, None]) * b
    results = {}
    for fit_translation in (False, True):
        translation = (
            errors.mean(axis=1) if fit_translation else np.zeros(len(candidates))
        )
        difference = errors - translation[:, None]
        rms = np.sqrt((difference**2).mean(axis=1))
        i = int(np.argmin(rms))
        results["fitTranslation" if fit_translation else "fixedOrigin"] = dict(
            bestYaw=float(candidates[i]),
            bestRmsPx=float(rms[i]),
            sourceShiftPx=float(translation[i]),
            at45RmsPx=float(rms[450]),
            residualPxAtBest=dict(zip(names, map(float, difference[i]), strict=True)),
        )
    return results


def analyze(front, middle, side):
    registration = load_json(CONTRACT)
    views = {
        name: silhouette(f)
        for name, f in zip(ART_IDS, (front, middle, side), strict=True)
    }
    expected = "274d904130ea47c481f60b038ad5fc976049ae7b01fa4ac52c63aa1166b42a21"
    if views["G01"]["bytes"] != 2298909 or views["G01"]["sha256"] != expected:
        raise ValueError("G01 is not the R13 original PNG")
    for art, view in views.items():
        if view["a128Height"] != registration["views"][art]["height"]:
            raise ValueError(f"Unexpected A128 source height: {art}")
    geometry = {}
    for art in ART_IDS:
        points = registration["landmarks"][art]
        view = registration["views"][art]
        geometry[art] = {
            metric: hypot(
                *(
                    local_landmark(registration, art, a)
                    - local_landmark(registration, art, b)
                )
            )
            for metric, a, b in (
                ("headHeightProxy", "crown", "chin"),
                ("nearLegProxy", "hipR", "ankleR"),
                ("nearUpperArmProxy", "shoulderR", "elbowR"),
            )
        }
        geometry[art]["shoulderSpanPx"] = (
            abs(points["shoulderL"][0] - points["shoulderR"][0])
            if points["shoulderL"]
            else None
        )
        geometry[art]["hipsSpanPx"] = abs(points["hipL"][0] - points["hipR"][0])
        geometry[art]["soleSpanPx"] = abs(view["sole"]["R"][0] - view["sole"]["L"][0])
    plan = TurnProfile.read(load_json(PROFILE))
    predicted = (
        abs(rotate(plan.common[0], 45)[0] - rotate(plan.common[1], 45)[0]) * 1240
    )
    middle_span = geometry["G01"]["soleSpanPx"]
    feet = {
        "proxySpanPx": predicted,
        "sourceSpanPx": middle_span,
        "differenceRawPx": middle_span - predicted,
        "differenceHeightNormalizedPx": middle_span * 1240 / views["G01"]["a128Height"]
        - predicted,
        "neutralRegistration": registration["views"]["G01"],
        "plannerStanceAt45": plan.stance(45),
        "plannerViewIDs": [view.art for view in plan.views],
    }
    return dict(
        views=views,
        landmarks=registration["landmarks"],
        dimensions=geometry,
        feet=feet,
        head=yaw_diagnosis(registration, ("nose", "mouth", "eyeR", "chin")),
        body=yaw_diagnosis(
            registration,
            (
                "neck",
                "chestJewel",
                "buckleUpper",
                "buckleLower",
                "shoulderR",
                "hipR",
                "wristR",
            ),
        ),
        legs=yaw_diagnosis(
            registration, ("hipR", "hipL", "kneeR", "kneeL", "ankleR", "ankleL")
        ),
        artworkAngleAccepted=False,
        neutralKeyQualifiedAtA128=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for path in ("front", "middle", "side", "output"):
        parser.add_argument(path, type=Path)
    args = parser.parse_args()
    save_json(args.output, analyze(args.front, args.middle, args.side))


if __name__ == "__main__":
    main()
