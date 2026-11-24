"""Pinned local portraits from the eight-character selection (2026-11-24)."""

from hashlib import sha256
import logging
from pathlib import Path

from assets import Invalid, member

PACK = Path(__file__).resolve().parents[2] / "references" / "AI角色素材精选_八模型_2026-11-24"
DEFAULT = "DeepSeek"
# SHA-256 from 来源与授权/精选素材清单.json. Artwork stays in the local pack.
PORTRAITS = {
    "GPT": (
        "03_透明动作_深海工坊/GPT/待机/01_站立待机.png",
        "8d7eeaff96cbbfd58bb83076512c1700b8c53f7e47d272fb32098d697fa35400",
    ),
    "Gemini": (
        "03_透明动作_深海工坊/Gemini/待机/01_站立待机.png",
        "83c1d48ccb29a13985f709fdd9d1170913c443c13420dbab42f2684dfe0f7391",
    ),
    "Claude": (
        "03_透明动作_深海工坊/Claude/待机/01_站立待机.png",
        "db3d6fa6d156841be9a58c0d54e165817086a45b664f82a211a5e2cf401c61f6",
    ),
    "DeepSeek": (
        "03_透明动作_深海工坊/DeepSeek/待机/01_站立待机.png",
        "937c94356f26de07cab3dada9dd542809c402775032f5c420d7cd8e9b4367128",
    ),
    "Kimi": (
        "03_透明动作_深海工坊/Kimi/待机/01_站立待机.png",
        "146e6def32114f81ddf0abb5a9d09bb02d5c5684505050e1a105c28252d24a19",
    ),
    "Qwen": (
        "01_立绘_ModelMuses/Qwen_白底全身立绘.jpg",
        "8dd8d624673c2dbbfa127b83057ec6e3982f5efa4e8783a7880f4b48c0d2c2b3",
    ),
    "GLM": (
        "01_立绘_ModelMuses/GLM_白底全身立绘.jpg",
        "cb35c1dcdb00990bf3892c2ffdb0575969ec6b3d9036041987700e6d8461fda8",
    ),
    "Grok": (
        "03_透明动作_深海工坊/Grok/待机/01_站立待机.png",
        "ca9a9f6fca180f8f7a66541f14f28e230fdeab16ce5cf45e4bc9db2a60ff4a24",
    ),
}


def read_portrait(name, root=PACK):
    path, expected = PORTRAITS[name]
    try:
        with member(root, path) as stream:
            data = stream.read()
    except FileNotFoundError:
        return None
    except (Invalid, OSError) as exc:
        logging.warning("Ignoring unavailable %s portrait %s: %s", name, path, exc)
        return None
    if sha256(data).hexdigest() != expected:
        logging.warning("Ignoring %s portrait with mismatched digest: %s", name, path)
        return None
    mime = "image/png" if path.endswith(".png") else "image/jpeg"
    return data, mime


def add_appearance_argument(parser):
    parser.add_argument("--appearance", choices=PORTRAITS, default=DEFAULT,
                        help="local display artwork (default: DeepSeek)")
