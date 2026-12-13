"""Serve each R26 study on a separate loopback port. Omit the garment for front."""

from functools import partial
from pathlib import Path
import os
from . import r20_live
from .r26 import Turn, Front

if __name__ == "__main__":
    args = r20_live.parse(r25=True)
    binding = (
        partial(Turn, front=args.front, art=args.garment)
        if args.garment
        else partial(
            Front,
            front=args.front,
            psd=Path(os.environ["WAVE_PSD"]),
            motions=Path(os.environ["MOTION_ROOT"]),
        )
    )
    with r20_live.create(args, binding) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
