"""Verify the offscreen and diagnostic-window probes. Never sample another window."""
import argparse
import csv
import hashlib
from pathlib import Path
import subprocess

import cv2 as cv
import numpy as np


def require(ok, name):
    if not ok:
        raise ValueError(name)


def gestures(folder):
    def shot(i):
        return np.fromfile(folder / f"shot-{i}.bgra", np.uint8).reshape(1040,600,4)

    for i in (570,706,801,930,1202,1330):
        image = shot(i)
        # Count isolated silhouette coverage, not highlights inside the hand.
        _, _, stats, _ = cv.connectedComponentsWithStats((image[:,:,3] > 3).astype('uint8'))
        islands = [area for x,y,_,_,area in stats[1:]
                   if 224 < x < 408 and 333 < y < 460 and area < 100]
        require(not islands, f"book silhouette F{i}")
    pull, release, support = map(shot, (706,801,1330))
    # A warm hand enters the upper corner while the dark cover is exposed.
    require(pull[370:392,347:368,2].mean() > support[370:392,347:368,2].mean()+65,
            "no raised hand")
    require(pull[419:448,338:357,2].mean()+10 < support[419:448,338:357,2].mean(),
            "grip stayed on cover")
    require(release[367:386,288:302,1].mean() < 195, "page over chest star")
    require(shot(2930)[416:450,365:398,2].mean() > 170 and
            shot(3040)[416:450,365:398,2].mean() < 55, "palm stayed aloft")
    print("six book silhouettes, raised grip, exposed cover, star, cheek release")


def verify(folder, diagnostic, movie, result):
    gestures(folder)
    with (folder / "frames.csv").open() as f:
        rows = list(csv.DictReader(f))
    require(len(rows) == 6024, "frame count")
    matrix = [r for r in rows if r["case"] == "matrix"]
    combos = {(int(r["expression"]),int(r["phone"]),int(float(r["yaw"]))) for r in matrix}
    require(combos == {(e,p,y) for e in range(1,13) for p in range(9) for y in (-12,0,12)}, "matrix")
    heads = set()
    for r in matrix:
        body = np.fromfile(folder / ("matrix-" + r["frame"] + ".bgra"),np.uint8).reshape(1040,600,4)
        require(body[330:340,280:287,3].min() > 235, "neck")
        heads.add(hashlib.sha256(body[150:331,180:390].tobytes()).digest())
    require(len(heads) == 324, "duplicate face")
    for width in ("220","300","440","600"):
        samples = [r for r in rows if r["width"] == width and r["squat"] == "180"]
        require(len(samples) >= 600, "contact coverage")
        for key in ("soleR","soleL","stool"):
            hashes = {r[key] for r in samples}
            require(len(hashes) == 1 and "" not in hashes, key)
    first = list(diagnostic.glob("window-*.bgra"))
    require(len(first) == 61 and {int(p.name.split("-")[1]) for p in first} == set(range(1,62)),
            "missing first drawable")
    for file in first:
        w,h = map(int,file.stem.split("-")[-1].split("x"))
        frame = np.fromfile(file,np.uint8).reshape(h,w,4)
        require((w,h) in ((300,520),(600,1040)), "window size")
        require(frame[0,0,3] == 0 and (frame[:,:,3] > 220).sum() > w*h*.1, "empty body")
        require(frame[:,:,2].max() > 210, "black frame")
    # Original sRGB readback before compositing or video compression. Three
    # transverse red-channel profiles span the painted palm/cheek contour.
    locked = [r for r in rows if r["case"] == "movie" and r["contact"] == "1.0"]
    require(len(locked) == 121, "contact duration")
    start = int(locked[0]["frame"])
    raw = subprocess.check_output([
        "ffmpeg","-v","error","-threads","2","-ss",str(start/60),"-i",str(movie),
        "-vf","crop=100:116:326:355","-frames:v",str(len(locked)),"-pix_fmt","bgra","-f","rawvideo","-"])
    images = np.frombuffer(raw,np.uint8).reshape(len(locked),116,100,4)
    positions, eyes = [], []
    with result.open("w",newline="") as f:
        out = csv.writer(f)
        out.writerow("frame yaw pitch min_alpha x371_y x378_y x386_y span min_contrast eye_red".split())
        for i,(image,row) in enumerate(zip(images,locked,strict=True)):
            require(int(row["frame"]) == start+i and float(row["yaw"]) == 0 and
                    float(row["pitch"]) == -2, "unlocked pose")
            borders, contrast = [], []
            for x,y in [(45,78),(52,74),(60,69)]:
                line = image[y-6:y+7,x,2].astype(int)
                j = int(np.argmin(line))
                contrast.append(min(line[0],line[-1])-line[j])
                borders.append(j+y-6)
            alpha = image[58:83,45:61,3].min()
            span = max(borders)-min(borders)
            require(alpha >= 245 and min(contrast) > 15 and 8 <= span <= 12, "open or lost seam")
            positions.append(borders)
            eyes.append(image[36:44,55:65,2].mean())
            out.writerow([row["frame"],row["yaw"],row["pitch"],alpha,*[355+p for p in borders],
                          span,min(contrast),round(eyes[-1],1)])
    require(np.ptp(positions,axis=0).max() <= 2 and np.ptp(eyes) > 3, "drift or static eye")
    print("324 face crops, four sizes, 61 first drawables, 121 palm profiles")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("folder","diagnostic","movie","result"):
        parser.add_argument(key,type=Path)
    verify(**vars(parser.parse_args()))
