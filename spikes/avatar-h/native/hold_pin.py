"""Emit a build-only pin. Without an approved key the extension stays disabled."""
from hashlib import sha256
import os
import stat


def digest():
    path = os.getenv("H10_PUBLIC_KEY")
    if not path:
        return "0" * 64
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size != 65:
            raise ValueError("expected regular X9.63 key")
        point = stream.read(66)
        if len(point) != 65 or point[0] != 4:
            raise ValueError("expected uncompressed P-256 point")
        return sha256(point).hexdigest()


if __name__ == "__main__":
    print(f'let holdPinDigest = "{digest()}"')
