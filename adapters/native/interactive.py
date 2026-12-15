"""Local PT01 entry point. Every launch creates an isolated, initially empty profile."""

import argparse
import json
import os
import platform
import subprocess
import threading
from pathlib import Path
from .launch import app, guard_checks, stamp
from .service import load, server_for
from .product import Interactive, Product


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", nargs=9)
    parser.add_argument("binary", type=Path)
    parser.add_argument("main", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "mode",
        choices=[
            "live",
            'quiet','missing','waiting','fulla','fullb','fullc','edita','editb','editc','comforter','silent','paired','care','chain','stress','muted',"sweepstop","sweepinput","sweepsend","sweepswitch","sweeprevoke","sweepend","wide","attentive","gentle","context","comfort","study","hands","palm","middle","little","cold","returnvoice","retire","matrixa","matrixb","matrixc","historya","historyb","emotions","phrases", "company", "variety", "cut", "rhythm", "compact", "regular", "reflow", "race", "rapid",
            "natural",
            "edge",
            "dialogue",
            "lifecycle",
            "smoke",
            "interrupt",
            "scope",
            "normal",
            "window",
            "views",
            "matrix",
            "recovery",
            "handoff",
            "small",
            "medium",
            "timeout",
            "thinkquit",
            "audioquit",
            "initial",
            "loadfail",
            "windowclose",
            "webgone",
            "crash",
            "forced",
        ],
    )
    args = parser.parse_args()
    os.umask(0o077)
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    qa = args.mode != "live"
    level = (
        int(os.getenv("QG_CAPTURE", "3"))
        if args.mode
        in (
            'quiet','missing','waiting','fulla','fullb','fullc','edita','editb','editc','comforter','silent','paired','care','chain','stress','muted',"sweepstop","sweepinput","sweepsend","sweepswitch","sweeprevoke","sweepend","wide","attentive","gentle","context","comfort","study","hands","palm","middle","little","cold","returnvoice","retire","matrixa","matrixb","matrixc","historya","historyb","emotions","phrases", "company", "variety", "cut", "rhythm", "compact", "regular", "reflow", "race", "rapid",
            "natural",
            "edge",
            "dialogue",
            "interrupt",
            "scope",
            "recovery",
            "handoff",
            "small",
            "medium",
            "audioquit",
        )
        else 0
    )
    level = {"window": 1, "views": 2}.get(args.mode, level)
    width = {"compact": 186, "regular": 372, "small": 186, "medium": 372}.get(args.mode, 564)
    if args.mode.startswith(("matrix", "history")) or args.mode == "recovery":
        width = 186
    if args.mode.startswith("sweep") or args.mode in ("gentle","attentive","little","cold","retire","returnvoice","study","comfort"):
        width = 186
    if args.mode == "middle":
        width = 372
    os.environ["QG_OFFER"] = "1" if args.mode.startswith("sweep") or args.mode in ("hands","palm","middle","little") else "0"
    os.environ["QG_ATTENTION"] = "A" if args.mode == "gentle" else "B"
    if args.mode in ('quiet','missing','waiting','fulla','edita','comforter','silent','paired','care','chain','muted'):
        width = 186
    if args.mode in ('fullb','editb'):
        width = 372
    if args.mode == 'chain':
        os.environ["QG_OFFER"] = "1"
    if args.mode == 'missing':
        os.environ["QG_LOCAL_WRITER"] = str(out / "missing-writer")
    if args.mode == 'muted':
        os.environ["QG_VOICE_OFF"] = "1"
    options = dict(
        direct=os.getenv("QG_DIRECT", "1") == "1",
        chatCapture=level >= 2,
        pcm=level >= 3,
        mode=args.mode,
        product=True,
        qa=qa,
        width=width,
        pixels="async",
        pose="direct",
        budget=22,
        responseBuffer=False,
        duration=240000 if args.mode.startswith(("matrix", "history", "sweep","chain","full")) else 110000,
        windowStream=level >= 1,
    )
    start = dict(**stamp(), options=options, platform=platform.platform())
    bundle = args.main.parent / "version.json"
    if bundle.is_file() and args.main.name == "host-src":
        start.update(json.loads(bundle.read_bytes()))
    else:
        for label, root in (("studio", Path.cwd()), ("main", args.main)):
            start[label] = subprocess.check_output(
                ["git", "-C", root, "log", "-1", "--format=%H %T"], text=True
            ).strip()
            start[label + "_dirty"] = bool(
                subprocess.check_output(["git", "-C", root, "status", "--porcelain"])
            )
    (out / "start.json").write_text(json.dumps(start))
    from .registration import verify

    package = verify(args.inputs)
    model, catalog, views = load(args.inputs)
    with Product(out, args.main, qa, package) as host:
        if qa:
            options["ids"] = host.ids
        # Simulated explicit quiet policy, independent of voice preference.
        host.quiet = args.mode == "quiet"
        server, access = server_for(model, catalog, views, out, host, Interactive)
        config = dict(
            **access, options=options, mode=args.mode, qa=qa, width=width, out=str(out)
        )
        with server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                checked = guard_checks(server, access)
                result = app(args.binary, config, out, server.channel, host)
            finally:
                server.shutdown()
                thread.join()
                server.finish_lease()
    (out / "exit.json").write_text(
        json.dumps(
            dict(
                **stamp(),
                code=result,
                guardChecks=checked,
                hostSocketClosed=not (host.state / "host.sock").exists(),
                **server.report(),
            )
        )
    )
    return result


if __name__ == "__main__":
    raise SystemExit(main())
