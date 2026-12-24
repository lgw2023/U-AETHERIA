"""Manage opt-in, checkout-local Codex skill copies using only the standard library."""

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parent
LOCAL = ROOT / ".agents" / "skills"
sys.path.insert(0, str(ROOT / "spikes/avatar"))
import public_guard

ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MARK = ".managed-sha256"


def require(ok, msg):
    if not ok:
        raise ValueError(str(msg))


def inventory(folder):
    require(folder.is_dir() and not folder.is_symlink(), folder)
    files = {}
    for p in sorted(folder.rglob("*")):
        require(not p.is_symlink(), f"symlink: {p}")
        if p.is_dir():
            continue
        require(p.is_file(), p)
        key = p.relative_to(folder).as_posix()
        if key.startswith("tests/__pycache__/") and p.suffix == ".pyc":
            continue
        public_guard.check_file(p)
        require(p.suffix in {".md", ".json", ".yaml", ".py", ".mjs", ".cpp", ".patch"} or key == MARK, p)
        raw = p.read_bytes()
        forbidden = (b"/" + "Users/".encode(), b"/" + "Volumes/".encode(), b"-----BEGIN " + b"PRIVATE KEY")
        require(not any(x in raw for x in forbidden), f"private content: {p}")
        require(not re.search(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----", raw), f"key material: {p}")
        files[key] = hashlib.sha256(raw).hexdigest()
    return files


def digest(folder):
    items = inventory(folder)
    items.pop(MARK, None)
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()


def fields(block, indent=""):
    # Deliberately small YAML profile: one scalar per line, JSON quotes for UI strings.
    out = {}
    for row in block.splitlines():
        if not row.strip():
            continue
        key, colon, value = row.removeprefix(indent).partition(":")
        require(row.startswith(indent) and colon and re.fullmatch("[a-z_]+", key) and key not in out, row)
        value = value.strip()
        require(value and ": " not in value.strip('"') and value[0] not in "#[&*!{|>", row)
        if key == "allow_implicit_invocation":
            require(value in ("true", "false"), row)
        elif not value.startswith('"'):
            require(value.lower() not in ("null", "~", "true", "false") and " #" not in value, row)
        out[key] = json.loads(value) if value.startswith('"') else value
    return out


def metadata(folder):
    raw = (folder / "SKILL.md").read_text()
    head, sep, body = raw.removeprefix("---\n").partition("\n---\n")
    require(raw.startswith("---\n") and sep and body.strip(), "missing frontmatter or instructions")
    props = fields(head)
    require(props.get("name") == folder.name and props.get("description", "").strip(), folder)
    ui = (folder / "agents/openai.yaml").read_text()
    interface, sep, policy = ui.removeprefix("interface:\n").partition("\npolicy:\n")
    require(ui.startswith("interface:\n") and sep, "missing interface/policy")
    values = fields(interface, "  ")
    require(
        all(values.get(k, "").strip() for k in ("display_name", "short_description", "default_prompt")),
        "interface",
    )
    require(fields(policy, "  ").get("allow_implicit_invocation") in ("true", "false"), "policy")


def destination(name):
    require(ID.fullmatch(name) and len(name) < 64, "invalid skill id")
    target = LOCAL / name
    for p in (LOCAL.parent, LOCAL, target):
        require(not p.is_symlink() and (not p.exists() or p.is_dir()), f"unsafe destination: {p}")
    require(target.resolve() == target and ROOT != Path.home().resolve(), "unsafe checkout")
    for root in (Path.home() / ".codex", Path.home() / ".agents", Path("/etc/codex")):
        require(not target.is_relative_to(root.resolve()), "global configuration")
    return target


def state(name):
    target = destination(name)
    if not target.exists():
        return "disabled [default]"
    marker = target / MARK
    actual = digest(target)
    require(marker.is_file() and marker.read_text() == actual, f"unmanaged or modified: {target}")
    return "enabled" if actual == digest(SOURCE / name) else "outdated"


def change(name, action):
    status = state(name)
    target = destination(name)
    if action == "disable":
        if target.exists():
            shutil.rmtree(target)
            for p in (LOCAL, LOCAL.parent):
                if not any(p.iterdir()):
                    p.rmdir()
    elif action in ("enable", "sync") and status != "enabled" and (action == "enable" or target.exists()):
        LOCAL.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=LOCAL) as tmp:
            stage = Path(tmp) / name
            shutil.copytree(SOURCE / name, stage, symlinks=True)
            fingerprint = digest(stage)
            require(fingerprint == digest(SOURCE / name), "source changed")
            (stage / MARK).write_text(fingerprint)
            previous = Path(tmp) / "old"
            if target.exists():
                target.rename(previous)
            try:
                stage.rename(target)
            except OSError:
                if previous.exists():
                    previous.rename(target)
                raise
    print(f"{name}: {state(name)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("status", "list", "verify", "enable", "disable", "sync"):
        cmd = sub.add_parser(action)
        if action == "verify":
            cmd.add_argument("name", nargs="?")
        elif action not in ("status", "list"):
            sel = cmd.add_mutually_exclusive_group(required=True)
            sel.add_argument("name", nargs="?")
            sel.add_argument("--all", action="store_true")
    args = parser.parse_args()
    files = inventory(SOURCE)
    require(not any(Path(k).name == MARK for k in files), "reserved marker")
    names = sorted(
        p.name for p in SOURCE.iterdir() if p.is_dir() and p.name not in ("tests", "__pycache__")
    )
    for name in names:
        destination(name)
        metadata(SOURCE / name)
    if getattr(args, "name", None):
        require(args.name in names, "unknown skill")
        names = [args.name]
    for name in names:
        state(name)
    for name in names:
        change(name, args.action)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as e:
        sys.exit(str(e))
