"""Run R21 locally with the unchanged R13/D36 lease protocol."""

from .r20_live import create, parse
from .r21 import Model

if __name__ == "__main__":
    with create(parse(), Model) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
