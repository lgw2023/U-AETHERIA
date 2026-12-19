"""Apply the product profile before importing modules that pin their protocol."""
import os
from pathlib import Path
import sys

FLAGS = ("UNIFIED_GATEWAY", "SCHEMA_PIPELINE", "SCHEMA_V2", "EMOTION_PROJECTION", "PROACTIVE_HINTS")


def configure():
    for flag in FLAGS:
        os.environ.setdefault("AETHERIA_" + flag, "1")


def launch():
    fallback = os.getenv("AETHERIA_LEGACY_APP")
    name = Path(fallback or os.getenv("AETHERIA_NATIVE_APP", "U-AETHERIA.app"))
    choices = [name] if name.is_absolute() else [Path.home()/"Applications"/name, Path("/Applications")/name]
    for candidate in choices:
        if candidate.is_dir() and candidate.suffix == ".app":
            os.execv("/usr/bin/open", ["open", str(candidate)])
    sys.exit("未找到应用。请先将应用从磁盘映像拖到「应用程序」。")
