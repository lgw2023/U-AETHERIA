"""Pixel checks for the four H7 static foreground proofs, independent of source fitting."""
import argparse
import csv
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from register import MASTER, read


def differences(proof, reference, alpha):
    changed = (proof != reference).any(axis=2)
    # Lower hanging sleeves on H01 are hidden in the review composite.
    protected = alpha == 0
    protected[1310:, :235] = False
    protected[1310:, 927:] = False
    return [protected.sum(), changed[protected].sum(), changed[:880].sum(),
            changed[870:950, 540:640].sum(), changed[1372:1455, 570:630].sum()]


def check(master, folder, stream):
    reference = np.asarray(read(master, MASTER))
    writer = csv.writer(stream)
    writer.writerow(["pose", "protected_px", "outside_changes", "head_changes",
                     "collar_changes", "buckle_changes", "open_lock_changes",
                     "spine_last_y", "clear_rows", "after_8px"])
    passed = True
    for k in "ACDB":
        proof = np.asarray(read(folder / f"proof{k}.png", MASTER))
        with Image.open(folder / f"alpha{k}.png") as im:
            if im.mode != "L" or im.size != MASTER or im.getextrema() != (0, 255):
                raise ValueError("expected full-size foreground coverage")
            alpha = np.asarray(im)
        counts = differences(proof, reference, alpha)
        passed &= not any(counts[1:])
        if k == "B":
            writer.writerow([k, *counts, "", "", "", ""])
            continue
        if k == "A":
            anchor = proof
        changed = (proof != anchor).any(axis=2)
        lock = changed[1116:1360, 280:620].sum()
        bottom = np.where(alpha[:, 550:613] >= 128)[0].max()
        clear = 1364 - bottom - 1
        passed &= lock == 0 and clear > 8
        writer.writerow([k, *counts, lock, bottom, clear, clear - 8])
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master", type=Path)
    parser.add_argument("proofs", type=Path)
    args = parser.parse_args()
    sys.exit(0 if check(args.master, args.proofs, sys.stdout) else 2)
