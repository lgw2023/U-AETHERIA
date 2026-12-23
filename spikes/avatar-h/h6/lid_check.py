"""Run on private lossless H6 audit PNGs. Pillow reads RGBA without resampling."""
import statistics
import sys
from pathlib import Path

from PIL import Image


def residual(image, cx, y):
    # Median of the darkest green-channel departure from a local skin ramp.
    # Only the old upper fold band is tested, never the mobile lash baseline.
    columns = []
    for x in range(cx-12, cx+13):
        strip = [image.getpixel((x, y+d))[1] for d in range(6, 36)]
        delta = max(strip[0]+(strip[-1]-strip[0])*i/29-strip[i] for i in range(4, 23))
        columns.append(max(0, delta))
    return statistics.median(columns)


def check(folder):
    for name in ("blink", "blink-65", "E04-28", "E04-67", "E12-67"):
        with Image.open(folder / (name+".png")) as image:
            if image.size != (1152, 1536) or image.mode != "RGBA":
                raise ValueError("expected native RGBA")
            values = [residual(image, 488, 528), residual(image, 683, 525)]
            print(name, *(round(value, 2) for value in values))
            if max(values) > 8:
                raise ValueError("upper fold regression")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
