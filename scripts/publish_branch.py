#!/usr/bin/env python3
"""Publish completed U-AETHERIA commits from a shared Git post-hook."""
import os
from pathlib import Path
import subprocess
import sys

ORIGIN = "https://github.com/lgw2023/U-AETHERIA.git"
GITLEAKS = Path(__file__).resolve().with_name("gitleaks")


def git(*args):
    return subprocess.check_output(["git", *args], text=True, timeout=60).strip()


def publish():
    branch = git("branch", "--show-current")
    if not branch:
        print("Detached HEAD: create a named development branch before publishing.", file=sys.stderr)
        return
    if git("remote", "get-url", "--push", "--all", "origin") != ORIGIN:
        raise ValueError("Unexpected origin push URL")
    head = git("rev-parse", "HEAD")
    # Mainline changes still need local acceptance and review.
    target = branch if branch != "main" else "lgw/main-review"
    if branch == "main" and git("for-each-ref", "--format=%(objectname)", "refs/remotes/origin/main") == head:
        return

    pending = [head, "--not", "--remotes=origin"]
    names = git("log", "-m", "--format=", "--name-only", "-z", *pending)
    for name in names.split("\0"):
        path = Path(name)
        if (path.name in {".env", "credentials.json", "live-route.json", "id_rsa", "id_ed25519"}
                or (path.name.startswith(".env.") and path.name != ".env.example")
                or path.suffix.lower() in {".p12", ".p8", ".key", ".pem", ".sqlite", ".db"}
                or {"live-runtime", "output"} & set(path.parts)):
            raise ValueError(f"Review local-only path before publishing: {name!r}")

    scan = [str(GITLEAKS), "--no-banner", "--redact", "--log-level=warn"]
    subprocess.run([*scan, "git", "--log-opts=-m " + " ".join(pending), "."],
                   check=True, timeout=120)
    messages = git("log", "--format=%B", *pending)
    subprocess.run([*scan, "stdin"], input=messages, text=True, check=True, timeout=60)

    # Pin the scanned object even if a concurrent process moves the local ref.
    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    subprocess.run(["git", "push", "--no-follow-tags", "origin",
                    f"{head}:refs/heads/{target}"], check=True, timeout=120)
    remote = git("ls-remote", "--exit-code", "--heads", "origin", f"refs/heads/{target}")
    if remote.split()[0] != head:
        raise ValueError("Remote tip changed during verification")
    print(f"Verified origin/{target} at {head[:12]}", file=sys.stderr)


if __name__ == "__main__":
    try:
        publish()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Local commit retained. Public push unconfirmed: {error}\n"
              "Review the failure, then run git hook run post-commit on this branch.",
              file=sys.stderr)
        sys.exit(1)
