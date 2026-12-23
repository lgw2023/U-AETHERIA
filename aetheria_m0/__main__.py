"""Local CLI for the Core and its supervised DSH runtime."""
import argparse
import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import sys
import uuid

if __name__ == "__main__":
    from .entry import configure, launch
    if len(sys.argv) == 1 and sys.platform == "darwin":
        launch()
    configure()

from . import core
from .live import read_route
from .host import Host, SOCKET, secure_root
from .memory_commands import COMMANDS as MEMORY_COMMANDS
from .persona_commands import COMMANDS as PERSONA_COMMANDS
from .social_commands import COMMANDS as SOCIAL_COMMANDS
from .wire import FRAME, ProtocolError, RequestRejected, receive, send

TERMINAL = {"completed", "cancelled", "failed", "unknown"}


def parser(*, development=False):
    cli = argparse.ArgumentParser(prog="python3 -m aetheria_m0")
    cli.add_argument("--state", type=Path, required=True, help="private directory for a single Host")
    commands = cli.add_subparsers(dest="command", required=True)
    for name in ("start", "_core"):
        start = commands.add_parser(name)
        start.add_argument("--adapter", choices=("mock", "dsh", "live"), required=True)
        if development:
            start.add_argument("--metal-preview", type=Path, metavar="PRIVATE_CONFIG")
        start.add_argument("--node", type=Path)
        start.add_argument("--dsh", type=Path)
        start.add_argument("--provider-port", type=int)
        start.add_argument("--persona-context", action="store_true", help="opt in to local Persona projection")
        start.add_argument("--social-context", action="store_true", help="opt in to local Relationship and Emotion test projection")
        start.add_argument("--emotion-test-windows", action="store_true", help="enable the M1.3 emotion validation strategies")
        start.add_argument("--cognitive-context-preview", action="store_true", help="compose a scoped context for the synthetic loopback DSH route")
        start.add_argument("--perception-preview", action="store_true", help="local L1 experiment (requires individual grants in Settings)")
        start.add_argument("--synthetic-idle", action="store_true", help=argparse.SUPPRESS)
        start.add_argument("--idle-helper", type=Path, help="prepared idle-only companion collector")
        start.add_argument("--perception-interval", type=int, default=5, help="preview sampling interval in seconds")
        start.add_argument("--perception-idle", type=int, default=30, help="preview idle threshold in seconds")
        start.add_argument("--perception-ttl", type=int, default=15000, help="preview observation lifetime in milliseconds")
        start.add_argument("--proactive-test-interval", type=int, help=argparse.SUPPRESS)
        start.add_argument("--fixture-faults", action="store_true", help=argparse.SUPPRESS)
    commands.add_parser("perception-settings")
    commands.add_parser("perception-pause")
    commands.add_parser("route-check")
    commands.add_parser("status")
    commands.add_parser("stop")
    submit = commands.add_parser("submit")
    submit.add_argument("text")
    submit.add_argument("--id", dest="operation", default=None)
    submit.add_argument("--interrupt", action="store_true")
    for name in ("get", "cancel", "watch"):
        commands.add_parser(name).add_argument("operation")
    for name in ("submit", "get", "cancel", "watch"):
        scoped = commands.choices[name]
        scoped.add_argument("--character", dest="character_id")
        scoped.add_argument("--conversation", dest="conversation_id")
    commands.add_parser("owner")
    commands.add_parser("character-list").add_argument("--after")
    create = commands.add_parser("character-create")
    create.add_argument("display_name")
    create.add_argument("--description", default="")
    create.add_argument("--language", default="zh")
    for name in ("character-get", "character-edit", "character-copy", "character-archive",
                 "character-restore", "conversation-create", "conversation-resume",
                 "conversation-archive", "conversation-history"):
        domain = commands.add_parser(name)
        domain.add_argument("character_id")
        if name in ("character-edit", "character-archive", "character-restore"):
            domain.add_argument("--expected-version", type=int, required=True)
        if name == "character-edit":
            domain.add_argument("--profile", type=json.loads, required=True)
        elif name == "character-copy":
            domain.add_argument("--display-name")
        elif name in ("conversation-resume", "conversation-archive", "conversation-history"):
            domain.add_argument("conversation_id")
        if name == "conversation-history":
            domain.add_argument("--cursor", type=json.loads)
            domain.add_argument("--limit", type=int, default=20)
    for method in sorted(MEMORY_COMMANDS | PERSONA_COMMANDS | SOCIAL_COMMANDS):
        local = commands.add_parser(method.replace("_", "-"))
        local.add_argument("character_id")
        local.add_argument("--params", type=json.loads, default={})
    return cli


async def request(state, method, **fields):
    path = secure_root(state, create=False)
    async with asyncio.timeout(6):
        reader, writer = await asyncio.open_unix_connection(path, limit=FRAME)
        try:
            await send(writer, {"method": method, **fields})
            response = await receive(reader)
            if "error" in response:
                raise RequestRejected(response["error"])
            return response["result"]
        finally:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()


async def watch(state, operation, **scope):
    after, generation = 0, None
    while True:
        status = await request(state, "events", operation=operation, after=after, generation=generation, **scope)
        if generation != status["generation"]:
            after, generation = 0, status["generation"]
        if status["omitted"]:
            print("[older transient chunks unavailable]", flush=True)
        for delta in status["deltas"]:
            print(delta["text"], end="", flush=True)
        after = status["cursor"]
        if status["state"] in TERMINAL and len(status["deltas"]) < 16:
            print()
            print(json.dumps(await request(state, "get", operation=operation, **scope), ensure_ascii=False))
            return
        await asyncio.sleep(0.15)


async def main(config):
    config.state = config.state.expanduser().absolute()
    if config.command == "route-check":
        route = read_route(config.state)
        ref = route.public.get("credential_ref")
        print(json.dumps({**route.snapshot(), **route.categories_status(route.enabled, route.offline_remaining(config.state)), "status": route.state,
                          "credential_present": bool(ref and os.environ.get(ref, "").strip())}, ensure_ascii=False))
        return
    if config.command in ("start", "_core"):
        if config.adapter == "live" and any((config.provider_port is not None, config.cognitive_context_preview,
                                             config.persona_context, config.social_context, config.fixture_faults,
                                             config.perception_preview, config.emotion_test_windows)):
            raise ProtocolError("live_route_conflicting_options")
        if config.cognitive_context_preview and config.adapter != "dsh":
            raise ProtocolError("cognitive_preview_requires_loopback_dsh")
        if config.adapter == "dsh" and (
            not config.node or not config.dsh or not config.provider_port or not 1 <= config.provider_port <= 65535
        ):
            raise ProtocolError("dsh_requires_node_bin_and_loopback_port")
        args = ["--adapter", config.adapter]
        if config.adapter in ("live", "dsh"):
            if not config.node or not config.dsh:
                raise ProtocolError("dsh_requires_node_and_bin")
            config.node = config.node.expanduser().resolve(strict=True)
            config.dsh = config.dsh.expanduser().resolve(strict=True)
            args.extend(["--node", str(config.node), "--dsh", str(config.dsh)])
            if config.adapter == "dsh":
                args.extend(["--provider-port", str(config.provider_port)])
        if config.synthetic_idle:
            if not config.idle_helper or not config.proactive_test_interval:
                raise ProtocolError("invalid_request")
            args.append("--synthetic-idle")
        if config.idle_helper:
            if config.perception_preview or (config.perception_interval, config.perception_idle, config.perception_ttl) != (5,30,15000):
                raise ProtocolError("invalid_request")
            config.idle_helper = config.idle_helper.expanduser().resolve(strict=True)
            args.extend(["--idle-helper", str(config.idle_helper)])
        if config.perception_preview:
            if not (1 <= config.perception_interval <= 120 and 1 <= config.perception_idle <= 3600 and
                    2*config.perception_interval*1000 <= config.perception_ttl <= 300000):
                raise ProtocolError("invalid_request")
            args.extend(["--perception-preview","--perception-interval",str(config.perception_interval),
                         "--perception-idle",str(config.perception_idle),"--perception-ttl",str(config.perception_ttl)])
        if config.persona_context:
            args.append("--persona-context")
        if config.social_context:
            args.append("--social-context")
        if config.emotion_test_windows:
            args.append("--emotion-test-windows")
        if config.cognitive_context_preview:
            args.append("--cognitive-context-preview")
        if config.proactive_test_interval is not None:
            if ((config.adapter != "live" and not config.fixture_faults) or not 10 <= config.proactive_test_interval <= 600
                    or (config.adapter == "live" and read_route(config.state).public.get("mode") != "local_fixture")):
                raise ProtocolError("invalid_request")
            args.extend(["--proactive-test-interval", str(config.proactive_test_interval)])
        if config.fixture_faults:
            args.append("--fixture-faults")
        if config.command == "start":
            await Host(config, args).run()
        else:
            await core.run(config)
        return
    fields = {key: value for key, value in vars(config).items() if key not in {"state", "command"} and value is not None}
    if config.command == "watch":
        await watch(config.state, **fields)
        return
    if config.command == "submit":
        fields["operation"] = config.operation or uuid.uuid4().hex
    elif config.command == "character-create":
        fields = {"profile": fields}
    elif config.command.replace("-", "_") in MEMORY_COMMANDS | PERSONA_COMMANDS | SOCIAL_COMMANDS:
        params = config.params
        if not isinstance(params, dict) or params.keys() & {"method", "id", "character_id"}:
            raise ProtocolError("invalid_request")
        fields = {**params, "character_id": config.character_id}
    result = await request(config.state, config.command.replace("-", "_"), **fields)
    if config.command == "stop":
        async with asyncio.timeout(10):
            while (config.state / SOCKET).exists():
                await asyncio.sleep(0.05)
    print(json.dumps(result, ensure_ascii=False))


def cli(*, development=False):
    os.umask(0o077)
    try:
        asyncio.run(main(parser(development=development).parse_args()))
    except ProtocolError as exc:
        core.diagnostic(str(exc))
        sys.exit(1)
    except (EOFError, OSError):
        core.diagnostic("local_runtime_unavailable")
        sys.exit(1)
    except Exception:
        core.diagnostic("local_runtime_failed")
        sys.exit(1)


if __name__ == "__main__":
    cli()
