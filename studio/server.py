"""Loopback-only workshop; accepts explicitly selected Recipes and ZIPs."""
from functools import partial
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from pathlib import Path
import tempfile
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from PIL import Image

from . import avatar, model_edit
from .action_stage import ActionStage
from .panel_preview import preview
from .compiler import compile_recipe
from .io import MAX_FILE, digest, json_bytes, read_json, zip_members

ROOT = Path(__file__).absolute().parents[1]
STATIC = {
    "/stage": ("stage.html", "text/html; charset=utf-8"),
    "/stage.css": ("stage.css", "text/css; charset=utf-8"),
    "/editor": ("editor.html", "text/html; charset=utf-8"),
    "/editor.js": ("editor.js", "text/javascript; charset=utf-8"),
    "/editor.css": ("editor.css", "text/css; charset=utf-8"),
    "/registration": ("registration.html", "text/html; charset=utf-8"),
    "/registration.js": ("registration.js", "text/javascript; charset=utf-8"),
    "/registration.css": ("registration.css", "text/css; charset=utf-8"),
    "/": ("index.html", "text/html; charset=utf-8"),
    "/studio.css": ("studio.css", "text/css; charset=utf-8"),
    "/studio.js": ("studio.js", "text/javascript; charset=utf-8"),
    "/realtime": ("realtime.html", "text/html; charset=utf-8"),
    "/mask-recipe.mjs": ("mask-recipe.mjs", "text/javascript; charset=utf-8"),
    "/upper-motion.mjs": ("upper-motion.mjs", "text/javascript; charset=utf-8"),
    "/live-mask.mjs": ("live-mask.mjs", "text/javascript; charset=utf-8"),
    "/mesh.mjs": ("mesh.mjs", "text/javascript; charset=utf-8"),
    "/pose-runtime.mjs": ("pose-runtime.mjs", "text/javascript; charset=utf-8"),
    "/webgl-adapter.mjs": ("webgl-adapter.mjs", "text/javascript; charset=utf-8"),
    "/realtime-player.mjs": ("realtime-player.mjs", "text/javascript; charset=utf-8"),
    "/realtime-page.mjs": ("realtime-page.mjs", "text/javascript; charset=utf-8"),
}


for module in ("stage", "desktop", "avatar", "shared-motion", "attention", "shared-gait", "shared-turn",
               "actors/surface", "actors/eyelid", "actors/brows", "actors/mouth", "actors/motion",
               "actors/sway", "actors/gait", "actors/views", "actors/blend", "actors/shared-response"):
    STATIC["/" + module + ".mjs"] = (module + ".mjs", "text/javascript; charset=utf-8")


def compile_zip(blob):
    with ZipFile(BytesIO(blob)) as archive, tempfile.TemporaryDirectory(prefix="import-", dir=ROOT / "out") as temp:
        root = Path(temp)
        entries = zip_members(archive)
        if "recipe.json" not in entries:
            raise ValueError("ZIP 需要在根目录包含 recipe.json")
        recipe = read_json(archive.read(entries["recipe.json"]))
        for name, entry in entries.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(entry))
        return compile_recipe(recipe, root)


class Workshop(BaseHTTPRequestHandler):
    def __init__(self, *args, catalog, panels=None, versions=None, stage=None, **kwargs):
        self.stage = stage
        self.versions = versions or ROOT / "out" / "versions"
        self.catalog = catalog
        self.panels = panels
        super().__init__(*args, **kwargs)

    def send_data(self, data, content_type="application/json; charset=utf-8", status=200, filename=None):
        self.send_response(status)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        policy = "default-src 'self'; object-src 'none'; frame-ancestors 'none'"
        if urlsplit(self.path).path == "/stage":
            policy += "; img-src 'self' data:; connect-src 'self' data:"
        self.send_header("Content-Security-Policy", policy)
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        allowed = f"127.0.0.1:{self.server.server_port}"
        return host == allowed and origin in (None, f"http://{allowed}")

    def do_GET(self):
        if not self.local():
            self.send_data(b'{"error":"loopback host required"}', status=403)
            return
        path = urlsplit(self.path).path
        if path.startswith("/model-edit/"):
            self.edit(path, write=False)
            return
        if path == "/stage-info":
            self.send_data(json_bytes(dict(base=self.stage.base, slots=list(self.stage.slots))
                                      if self.stage else None))
            return
        if path.startswith("/stage-data/") and self.stage:
            try:
                _, _, model, key = path.split("/")
                if model != self.stage.base[:24]:
                    raise ValueError("动作包不属于此模型")
                if key.endswith(".avatar"):
                    revision = key[:-7]
                    payload = avatar.export(self.stage, self.versions, revision)
                    self.send_data(payload, "application/octet-stream", filename=f"Avatar-{revision[:12]}.avatar")
                    return
                result = self.stage.rig if key == "rig" else self.stage.variant(self.versions, key)
                self.send_data(json_bytes(result))
            except (OSError, ValueError, KeyError, TypeError, IndexError):
                self.send_data(json_bytes({"error": "无法载入动作版本，请检查版本和部件绑定"}), status=400)
            return
        if path in STATIC:
            name, content_type = STATIC[path]
            self.send_data((ROOT / "web" / name).read_bytes(), content_type)
            return
        if path == "/registration/project":
            self.send_data(self.panels or b"null")
            return
        if path == "/catalog":
            self.send_data(json_bytes({key: pack["name"] for key, pack in self.catalog.items()}))
            return
        if path.startswith("/package/"):
            _, _, key, name = path.split("/", 3) if path.count("/") >= 3 else ("", "", "", "")
            data = self.catalog.get(key, {}).get("files", {}).get(name)
            if data is not None:
                self.send_data(data, "image/png" if name.endswith(".png") else "application/json; charset=utf-8")
                return
        self.send_data(b'{"error":"resource unavailable"}', status=404)

    def edit(self, path, *, write):
        try:
            _, _, key, operation = path.split("/")
            files = self.catalog[key]["files"]
            folder = self.versions / digest(files["manifest.json"])
            if not write:
                result = (model_edit.versions(folder) if operation == "versions"
                          else model_edit.load(folder, operation))
            else:
                size = int(self.headers.get("Content-Length", "-1"))
                if (operation not in ("check", "save", "fit") or not 1 <= size <= model_edit.LIMIT
                        or self.headers.get("Content-Type") != "application/json"):
                    raise ValueError("需要有效的本机版本数据")
                result = model_edit.resolve(files, read_json(self.rfile.read(size)), fit=operation == "fit")
                if operation == "save":
                    result = {"id": model_edit.save(folder, result)}
            self.send_data(json_bytes(result))
        except (ValueError, KeyError, TypeError, OSError, OverflowError, RecursionError,
                Image.DecompressionBombError, SyntaxError) as error:
            self.send_data(json_bytes({"error": str(error)}), status=400)

    def do_POST(self):
        if self.local() and self.path.startswith("/model-edit/"):
            self.edit(self.path, write=True)
            return
        if self.path == "/registration/preview":
            if not self.local() or self.headers.get("Content-Type") != "application/json":
                self.send_data(b'{"error":"local JSON required"}', status=403)
                return
            try:
                size = int(self.headers.get("Content-Length", "-1"))
                if not 1 <= size <= 7_000_000:
                    raise ValueError("Invalid preview size")
                result = preview(read_json(self.rfile.read(size)))
                self.send_data(json_bytes(result))
            except (ValueError, KeyError, TypeError, OSError, OverflowError, RecursionError,
                    Image.DecompressionBombError, SyntaxError) as error:
                self.send_data(json_bytes({"error": str(error)}), status=400)
            return
        if not self.local() or self.path != "/import" or self.headers.get("Content-Type") != "application/zip":
            self.send_data(b'{"error":"local ZIP required"}', status=403)
            return
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            if not 1 <= size <= MAX_FILE:
                raise ValueError("ZIP 大小超出限制")
            files = compile_zip(self.rfile.read(size))
            manifest = read_json(files["manifest.json"])
            key = digest(files["manifest.json"])[:24]
            self.catalog[key] = {"name": manifest["package_id"], "files": files}
            self.send_data(json_bytes({"key": key, "name": manifest["package_id"]}))
        except (ValueError, KeyError, TypeError, OSError, BadZipFile) as error:
            self.send_data(json_bytes({"error": str(error)}), status=400)


def run(port, inputs, registration=None, versions=None, stage=None):
    (ROOT / "out").mkdir(exist_ok=True)
    items = [ROOT / "fixtures" / name / "recipe.json" for name in ("wide", "tall")]
    catalog = {}
    for item in items + inputs:
        recipe = read_json(item.read_bytes())
        files = compile_recipe(recipe, item.parent)
        key = digest(files["manifest.json"])[:24]
        catalog[key] = {"name": recipe["package_id"], "files": files}
    panels = None
    if registration:
        if registration.stat().st_size > 32_000_000:
            raise ValueError("Panel file too large")
        project = read_json(registration.read_bytes())
        if not isinstance(project, dict) or project.get("version") != 1 or not project.get("frames"):
            raise ValueError("Expected registration project v1")
        panels = json_bytes(project)
    actions = ActionStage(stage, catalog) if stage else None
    handler = partial(Workshop, stage=actions, catalog=catalog, panels=panels, versions=versions)
    with HTTPServer(("127.0.0.1", port), handler) as server:
        print(f"Workshop http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
