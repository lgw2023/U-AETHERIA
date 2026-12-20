"""Static checks for the native host and renderer. GPU fixtures stay local."""
from pathlib import Path
import re

root = Path(__file__).resolve().parents[2] / "spikes"
metal = root / "avatar-studio/adapters/metal"
native = root / "avatar/native"
prohibited = re.compile(r"webkit|javascriptcore|jscontext|\bjsc\b|feiyu|ultrahardcore", re.I)
errors = []
for directory in (metal, native):
    for path in directory.rglob("*"):
        if path.suffix not in {".h", ".hpp", ".inc", ".mm", ".m", ".metal", ".swift", ".sh"}:
            continue
        source = path.read_text()
        if prohibited.search(source):
            errors.append(f"{path.name}: forbidden dependency, host or character coupling")
        if directory == metal and re.search(r"NSRegularExpression|\b(?:std::)?regex\b", source):
            errors.append(f"{path.name}: review regex use in renderer")
if not re.search(r"static constexpr size_t budget\s*=\s*24\s*<<\s*20\s*;",
                 (metal / "StagePool.hpp").read_text()):
    errors.append("StagePool must keep the 24 MiB limit")
if errors:
    raise SystemExit("\n".join(errors))
print("Native renderer boundaries passed")
