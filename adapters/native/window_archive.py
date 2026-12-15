"""Read R31 standalone or R36 lossless delta BGRA archives in capture order."""
import struct
import zlib
import numpy as np


def frames(folder, width, height):
    path = folder / "window.delta"
    previous = None
    with (path if path.exists() else folder / "window.zlib").open("rb") as stream:
        while header := stream.read(8):
            seq, size = struct.unpack("<II", header)
            data = zlib.decompress(stream.read(size))
            if len(data) != width*height*4:
                raise ValueError("invalid window geometry")
            values = np.frombuffer(data, np.uint8)
            if seq & 0x80000000:
                if previous is None:
                    raise ValueError("orphaned delta")
                values = values + previous
            previous = values
            yield seq & 0x7fffffff, values.tobytes()
