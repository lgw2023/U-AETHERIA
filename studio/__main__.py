"""Command line interface for compiling and previewing a Studio Recipe."""
import argparse
from pathlib import Path
import sys
from zipfile import BadZipFile

from .compiler import compile_recipe, publish
from .inventory import inventory
from .io import json_bytes, read_json
from .recipe import validate


def main():
    parser = argparse.ArgumentParser(prog="python -m studio")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("validate", "compile"):
        sub = commands.add_parser(command)
        sub.add_argument("recipe", type=Path)
        if command == "compile":
            sub.add_argument("--inputs", type=Path)
            sub.add_argument("--out", type=Path, required=True)
    inspect = commands.add_parser("inventory")
    inspect.add_argument("input", type=Path)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=18960)
    serve.add_argument("--catalog", type=Path, action="append", default=[])
    args = parser.parse_args()
    try:
        if args.command == "inventory":
            sys.stdout.buffer.write(json_bytes(inventory(args.input)))
        elif args.command == "serve":
            from .server import run
            run(args.port, args.catalog)
        else:
            recipe = read_json(args.recipe.read_bytes())
            if args.command == "validate":
                validate(recipe)
                print("Recipe v1 valid")
            else:
                compiled = compile_recipe(recipe, args.inputs or args.recipe.parent)
                print(publish(compiled, args.out))
    except (ValueError, KeyError, OSError, BadZipFile) as error:
        parser.exit(1, f"Studio: {error}\n")


if __name__ == "__main__":
    main()
