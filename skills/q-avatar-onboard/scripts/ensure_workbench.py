"""Prepare a private external workbench. No user-wide skill installation."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "spikes/avatar/public_guard.py").is_file())
NATIVE = ROOT / "spikes/avatar/native"
METAL = ROOT / "spikes/avatar-studio/adapters/metal"
LOCK = json.loads((HERE.parent / "references/external-tools-lock.json").read_text())
NAMES = ("whitebox-live2d", "mvrks-image-to-live2d", "zeikar-iki", "selected-mit-utils", "promptsoul")
GLOBAL = [Path.home() / n for n in (".agents", ".codex")] + [Path("/etc/codex")]


def require(test, message):
    if not test:
        raise ValueError(str(message))


def outside(path):
    p = Path(path).expanduser().resolve()
    for forbidden in [ROOT, *GLOBAL]:
        require(
            not p.is_relative_to(forbidden.resolve()) and not forbidden.resolve().is_relative_to(p),
            "unsafe workbench",
        )
    return p


WB = outside(os.getenv("AETHERIA_WORKBENCH_DIR", ROOT.parent / "U-AETHERIA-Workbench"))


def local(*parts):
    p = WB.joinpath(*parts)
    require(p.resolve() == p and p.is_relative_to(WB), f"unsafe output {p}")
    return p


VENDOR = local("00_vendor_repos")
ENV = local("01_offline_env")
KEYS = local("04_trust_keys")
OUT = local("05_deliverables")
PYTHON = ENV / ".venv/bin/python3"


def run(*args, **options):
    return subprocess.run(args, check=True, **options)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bootstrap_sources():
    manifest = ENV / "VENDOR_MANIFEST.json"
    if manifest.exists():
        # The offline distribution retains a reviewed subset without Git objects.
        rows = json.loads(manifest.read_text())
        require(len(rows) == len(LOCK), "offline manifest length")
        for spec, row in zip(LOCK, rows):
            require(
                all(row[k] == spec[k] for k in ("url", "commit")) and row["spdx"] == spec["license"],
                "vendor lock",
            )
            for name, sha in row["sha256"].items():
                path = local(VENDOR, row["directory"], name)
                require(path.is_relative_to(VENDOR) and digest(path) == sha, name)
    else:
        for spec, name in zip(LOCK, NAMES, strict=True):
            path = local(VENDOR, name)
            url, sha = spec["url"], spec["commit"]
            require(
                re.fullmatch(r"https://github.com/[\w.-]+/[\w.-]+", url)
                and re.fullmatch("[a-f0-9]{40}", sha),
                "bad lock",
            )
            if not path.exists():
                with tempfile.TemporaryDirectory(dir=VENDOR) as tmp:
                    repo = Path(tmp) / "src"
                    run("git", "init", "-q", repo)
                    run("git", "-C", repo, "fetch", "--depth=1", url, sha)
                    run("git", "-C", repo, "-c", "core.hooksPath=/dev/null", "checkout", "--detach", sha)
                    repo.rename(path)
            require(
                subprocess.check_output(["git", "-C", path, "rev-parse", "HEAD"], text=True).strip() == sha,
                name,
            )
            run("git", "-C", path, "diff", "--quiet", "HEAD", "--")
    iki = VENDOR / NAMES[2]
    if not (iki / "packages/mcp/dist/index.js").exists():
        run("pnpm", "install", "--frozen-lockfile", "--ignore-scripts", cwd=iki)
        run("pnpm", "--filter", "@ikijs/mcp...", "run", "build", cwd=iki)
    motion = VENDOR / NAMES[4] / "lib/server/motion-authoring.ts"
    require(
        digest(motion) == "eda96f93e8952572323e90c812c275ce9bd6f1782e4a2f3be7871ae8611123c2",
        "motion source",
    )
    return next((VENDOR / NAMES[3]).rglob("nb3_parts.py")).parent


def setup_keys():
    private = local(KEYS, "local.pem")
    public = local(KEYS, "Avatar.p256")
    if not private.exists() and not public.exists():
        with tempfile.TemporaryDirectory(dir=KEYS) as temp:
            key = Path(temp) / "key"
            run("/usr/bin/openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", key)
            der = run(
                "/usr/bin/openssl", "ec", "-in", key, "-pubout", "-outform", "DER", capture_output=True
            ).stdout
            os.link(key, private)
            with public.open("xb") as f:
                f.write(der[-65:])
    require(private.is_file() and not private.stat().st_mode & 0o077, "private key must be private")
    sys.path.insert(0, str(NATIVE))
    import release

    point, _ = release.trust_root(None, None, public, None)
    der = run(
        "/usr/bin/openssl",
        "ec",
        "-in",
        private,
        "-pubout",
        "-outform",
        "DER",
        capture_output=True,
        stdin=subprocess.DEVNULL,
    ).stdout
    require(der[-65:] == point, "key mismatch")


def ensure():
    os.umask(0o077)
    for directory in (WB, VENDOR, ENV, KEYS, OUT):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    util = bootstrap_sources()
    binary = local(ENV, "underpaint")
    if not binary.exists():
        flags = subprocess.check_output(
            ["pkg-config", "--cflags", "--libs", "libpng", "cairo"], text=True
        ).split()
        include = VENDOR / NAMES[1] / "skills/image-to-live2d/scripts/rigpack"
        run(
            "xcrun",
            "clang++",
            "-std=c++17",
            "-O2",
            "-I",
            include,
            HERE / "underpaint.cpp",
            "-o",
            binary,
            *flags,
        )
    if not (ENV / ".venv").exists():
        run("uv", "venv", "--python", "3.12.12", ENV / ".venv")
    libs = "import cv2, numpy, PIL, scipy, psd_tools, cryptography"
    if subprocess.run([PYTHON, "-B", "-c", libs], capture_output=True).returncode:
        run(
            "uv",
            "pip",
            "install",
            "--python",
            PYTHON,
            "pillow",
            "numpy",
            "scipy",
            "psd-tools",
            "opencv-python",
            "cryptography",
        )
    setup_keys()
    sys.path[:0] = [str(METAL), str(VENDOR / NAMES[0] / "scripts"), str(util)]


if __name__ == "__main__":
    ensure()
    print("Ready", WB)
