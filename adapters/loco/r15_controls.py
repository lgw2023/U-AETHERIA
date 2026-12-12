"""Exercise R15 registered raster and R09 WebGL2 on the same browser canvas."""

from . import r14_controls
from .r15_witness import parse_reference


def main():
    builder, remaining = parse_reference()
    r14_controls.main(builder, remaining)


if __name__ == "__main__":
    main()
