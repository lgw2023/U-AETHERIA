"""Start an independent R27 lease server."""

from functools import partial
from . import r20_live
from .r27 import Front, Turn

if __name__ == "__main__":
    args = r20_live.parse(r25=True)
    binding = (
        partial(Turn, front=args.front, art=args.garment)
        if args.garment
        else partial(Front, front=args.front)
    )
    with r20_live.create(args, binding) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
