"""Offline H10 packer. Inputs are straight sRGB crops, registered in 800 x 2080."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import struct

import cv2 as cv
import numpy as np
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

SEAT = bytes.fromhex("36ea76cf0f3c96a328f324b51db8b5e4f2dfbc14d5bb9c3bb45aec18209bdda8")
LAYERS = ("under_patch", "book_closed", "arm_left_spine", "arm_right_cradle")
LIMITS = (210, 220, 230, 228)
POINTS = ("spine_top", "spine_bottom", "fore_top", "fore_bottom", "star_center")
S2 = np.float32([[407, 815], [395, 949], [549, 781], [523, 918], [489, 836]])
CAP = 896 * 1024
SIGN = ec.ECDSA(hashes.SHA256())


def check(ok, message):
    if not ok:
        raise ValueError(message)


def registration(points, rect):
    # Fit the four corners only. The independently marked star tests the fit.
    x, y, w, h = rect
    p = np.float32(points)
    check(p.shape == (5, 2) and np.isfinite(p).all() and
          (p >= [x, y]).all() and (p < [x+w, y+h]).all(), "book landmarks")
    check(cv.isContourConvex(p[[0, 2, 3, 1]]) and p[0, 0] < p[2, 0] and
          p[0, 1] < p[1, 1], "cover orientation")
    matrix = cv.getPerspectiveTransform(p[:4], S2[:4])
    err = cv.perspectiveTransform(p[None], matrix)[0] - S2
    rms = float(np.sqrt(np.mean(np.sum(err**2, axis=1))))
    check(rms <= .35, "registration RMSE")
    return rms


def levels(w, h):
    for _ in range(11):
        yield w, h
        if w == h == 1:
            return
        w, h = max(1, w//2), max(1, h//2)
    raise ValueError("mip depth")


def blocks(image):
    h, w, _ = image.shape
    check(image.dtype == np.uint8 and not any(edge[:, :, 3].any() for edge in
          (image[:2], image[-2:], image[:, :2], image[:, -2:])), "alpha rim")
    f = image.astype(np.float32)/255
    rgb, alpha = f[:, :, :3], f[:, :, 3:]
    alpha[alpha < .014] = 0
    rgb[:] = np.where(rgb <= .04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)*alpha
    for width, height in levels(w, h):
        if (width, height) != (w, h):
            f = cv.resize(f, (width, height), interpolation=cv.INTER_AREA)
        pixels = np.clip(f, 0, 1)
        pixels[:, :, :3] = np.sqrt(pixels[:, :, :3])
        padded = np.zeros(((height+15)//16*16, (width+15)//16*16, 4), np.uint8)
        padded[:height, :width] = np.rint(pixels*255)
        for row in range(0, height, 16):
            for col in range(0, width, 16):
                block = padded[row:row+16, col:col+16]
                yield block.tobytes() if block[:, :, 3].any() else None


def crop(rect):
    x, y, w, h = rect
    check(all(v % 16 == 0 for v in rect) and 0 <= x < x+w <= 800 and
          736 <= y < y+h <= 2080, "crop")


def validate(data):
    check(160 <= len(data) <= CAP and data[:8] == b"UAH10v01" and
          data[8:40] == SEAT and not any(data[132:160]), "binding")
    layers, tiles, entries, flags = struct.unpack_from("<4H", data, 72)
    check(layers == 4 and 1 <= tiles <= 888 and 1 <= entries <= 3072 and
          flags == 0 and len(data) == 160+2*entries+1024*tiles, "length")
    rects = list(struct.iter_unpack("<4h", data[80:112]))
    points = np.frombuffer(data[112:132], "<u2").reshape(5, 2)/16
    table = struct.unpack_from(f"<{entries}H", data, 160)
    pos = count = 0
    sizes = []
    for rect, limit in zip(rects, LIMITS, strict=True):
        crop(rect)
        end = pos + sum(((w+15)//16)*((h+15)//16) for w, h in levels(*rect[2:]))
        check(end <= entries, "map length")
        ids = table[pos:end]
        sizes.append(len(set(ids)-{0}))
        check(0 < sizes[-1] <= limit, "layer budget")
        for index in ids:
            check(index <= count+1, "tile order")
            count = max(index, count)
        pos = end
    check(count == tiles and pos == entries, "unused data")
    return dict(tiles=tiles, entries=entries, layers=sizes, bytes=len(data),
                gpu=8192+1024*tiles, rmse=registration(points, rects[1]))


def encode(planes, points):
    header = bytearray(160)
    header[:40] = b"UAH10v01"+SEAT
    source = sha256()
    table, bank = [], {}
    for i, (x, y, image) in enumerate(planes):
        h, w, channels = image.shape
        check(i < 4 and channels == 4, "layer")
        crop((x, y, w, h))
        struct.pack_into("<4h", header, 80+8*i, x, y, w, h)
        source.update(image.tobytes())
        for block in blocks(image):
            table.append(0 if block is None else bank.setdefault(block, len(bank)+1))
            check(len(bank) <= 888 and len(table) <= 3072, "atlas budget")
    check(len(planes) == 4, "layer count")
    anchors = np.rint(np.float64(points)*16)
    check(anchors.shape == (5, 2) and (anchors >= 0).all() and (anchors <= 65535).all(), "anchors")
    header[112:132] = anchors.astype("<u2").tobytes()
    source.update(header[80:132])
    header[40:72] = source.digest()
    struct.pack_into("<4H", header, 72, 4, len(bank), len(table), 0)
    data = bytes(header)+np.asarray(table, "<u2").tobytes()+b"".join(bank)
    validate(data)
    return data


def read(path, cap):
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(fd)
        check(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= cap, "file type or size")
        data = stream.read(cap+1)
        check(len(data) == st.st_size, "changed file")
        return data


def issue(root, data, key=None):
    validate(data)
    key = key or ec.generate_private_key(ec.SECP256R1())
    check(isinstance(key, ec.EllipticCurvePrivateKey) and isinstance(key.curve, ec.SECP256R1), "P-256")
    pub = key.public_key().public_bytes(serialization.Encoding.X962,
                                        serialization.PublicFormat.UncompressedPoint)
    (root/"pin").mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, payload in (("H10.bin", data), ("H10.bin.sig", key.sign(data, SIGN)), ("pin/6", pub)):
        with (root/name).open("xb") as stream:
            stream.write(payload)
    return pub


def verify(root, trusted):
    pub = read(root/"pin/6", 65)
    check(len(pub) == 65 and pub == trusted, "pin")
    data = read(root/"H10.bin", CAP)
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub)
    key.verify(read(root/"H10.bin.sig", 128), data, SIGN)
    return validate(data)


def synthetic():
    planes = []
    for (x, y, w, h), color in zip([(160, 960, 400, 128), (272, 768, 192, 256),
                                    (160, 816, 192, 192), (352, 912, 192, 160)],
                                   [(92, 72, 115), (34, 51, 86), (202, 143, 126), (235, 187, 160)]):
        a = np.zeros((h, w, 4), np.uint8)
        a[8:-8, 8:-8] = (*color, 255)
        planes.append((x, y, a))
    corners = np.float32([[280, 776], [280, 1015], [455, 776], [455, 1015]])
    points = cv.perspectiveTransform(S2[None], cv.getPerspectiveTransform(S2[:4], corners))[0]
    star = tuple(np.rint(points[4]-[272, 768]).astype(int))
    cv.circle(planes[1][2], star, 6, (255, 212, 110, 255), -1)
    return planes, points


def registered(root):
    spec = json.loads((root/"registration.json").read_text())
    planes = []
    for name in LAYERS:
        raw = cv.imread(str(root/(name+".png")), cv.IMREAD_UNCHANGED)
        check(raw is not None and raw.ndim == 3 and raw.shape[2] == 4, "RGBA crop")
        planes.append((*spec[name], cv.cvtColor(raw, cv.COLOR_BGRA2RGBA)))
    return planes, [spec[name] for name in POINTS]


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--synthetic", action="store_true")
    mode.add_argument("--input", type=Path)
    mode.add_argument("--verify", type=Path, metavar="TRUSTED_PUBLIC_KEY")
    parser.add_argument("--key", type=Path, help="external P-256 PEM private key")
    args = parser.parse_args()
    if args.verify:
        pin = read(args.verify, 65)
    else:
        art = synthetic() if args.synthetic else registered(args.input)
        signer = serialization.load_pem_private_key(read(args.key, 4096), None) if args.key else None
        pin = issue(args.scene, encode(*art), signer)
    print(json.dumps(verify(args.scene, pin)))
