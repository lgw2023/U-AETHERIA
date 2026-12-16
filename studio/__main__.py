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
    package = commands.add_parser("pack-avatar", help="export a saved revision for offline playback")
    package.add_argument("recipe", type=Path)
    package.add_argument("--stage", type=Path, required=True)
    package.add_argument("--versions", type=Path, required=True)
    package.add_argument("--revision", required=True)
    package.add_argument("--interaction", type=Path)
    package.add_argument("--out", type=Path, required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--stage", type=Path, help="registered local action package")
    serve.add_argument("--versions", type=Path, help="local model edit revisions")
    serve.add_argument("--registration", type=Path, help="local panel project JSON")
    serve.add_argument("--port", type=int, default=18960)
    serve.add_argument("--catalog", type=Path, action="append", default=[])
    profile = commands.add_parser("motion-profile", help="draft shared motion bindings")
    profile.add_argument("recipe", type=Path)
    review = commands.add_parser("compare", help="build a local offline motion comparison")
    review.add_argument("--model", action="append", nargs=2, metavar=("RECIPE", "PROFILE"), required=True)
    review.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "motion-profile":
            from .shared_motion import template
            sys.stdout.buffer.write(json_bytes(template(read_json(args.recipe.read_bytes()))))
        elif args.command == "compare":
            from .shared_motion import compare
            sys.stdout.buffer.write(json_bytes(compare(args.model, args.out)))
        elif args.command == "inventory":
            sys.stdout.buffer.write(json_bytes(inventory(args.input)))
        elif args.command == "pack-avatar":
            from .avatar import build
            sys.stdout.buffer.write(json_bytes(build(args)))
        elif args.command == "serve":
            from .server import run
            run(args.port, args.catalog, args.registration, args.versions, args.stage)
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
