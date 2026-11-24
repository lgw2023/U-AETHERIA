"""Submit a tiny generated PNG to the pinned SDK and an isolated loopback mock."""

import argparse
from base64 import b64decode, b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from struct import pack
import sys
from tempfile import TemporaryDirectory
from zlib import compress, crc32

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dsh-runtime"))
from probe_dsh import DSH, Endpoint, Messages, provider


def generated_png():
    def chunk(name, data):
        return pack(">I", len(data)) + name + data + pack(">I", crc32(name + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", compress(b"\x00\x00\x65\xff\x00\x65\xff" * 2)) + chunk(b"IEND", b""))


class ImageMessages(Messages):
    def do_POST(self):
        if self.path != "/v1/messages" or self.headers.get("x-api-key") != self.server.key:
            self.server.other_requests.append({"kind": "files" if self.path.startswith("/v1/files") else "other",
                                               "bytes": int(self.headers.get("Content-Length", "0"))})
            self.send_error(403)
            return
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        body = json.loads(raw)
        blocks = [block for message in body["messages"] if isinstance(message["content"], list)
                  for block in message["content"] if isinstance(block, dict)]
        images = [block for block in blocks if block.get("type") == "image"]
        self.server.images.append({"image_blocks": len(images), "request_bytes": len(raw),
                                   "source_types": [block.get("source", {}).get("type") for block in images]})
        self.server.images[-1]["base64_image_sha256"] = [
            sha256(b64decode(block["source"]["data"], validate=True)).hexdigest()
            for block in images if block.get("source", {}).get("type") == "base64"
        ]
        self.rfile = BytesIO(raw)
        super().do_POST()


class ImageEndpoint(Endpoint):
    def __init__(self, key):
        super().__init__(key, ImageMessages)
        self.images = []
        self.other_requests = []


def probe(node, dsh, model):
    package = json.loads((dsh.parent.parent / "package.json").read_text())
    if (package["name"], package["version"]) != ("@deepseek-ai/dsh", "0.2.2-rc.5"):
        raise ValueError("Use the DSH version from m0/runtime/package-lock.json")
    png = generated_png()
    with TemporaryDirectory(prefix="aeth-synthetic-vision-") as temp:
        root = Path(temp)
        with provider("image-spike", ImageEndpoint) as endpoint, DSH([node, str(dsh)], root, endpoint) as sandbox:
            initialized = sandbox.rpc("initialize", cwd=str(sandbox.cwd), provider="deepseek-official",
                                      model=model, approvalRequests=True)
            assert initialized["serverInfo"]["name"] == "deepseek-harness-sdk-runtime"
            image = {"type": "image", "mimeType": "image/png", "data": b64encode(png).decode()}
            blocks = [{"type": "text", "text": "Synthetic 2-by-2 fixture"}, image]
            assert len(json.dumps(blocks).encode()) < 1024
            bad = sandbox.response(sandbox.request("session/prompt", sessionId="bad-image",
                                                   contentBlocks=[dict(image, data="AAAA")]))
            accepted = sandbox.response(sandbox.request("session/prompt", sessionId="image-spike",
                                                        contentBlocks=blocks))
            result = sandbox.response(sandbox.request("session/wait", sessionId="image-spike"),
                                      timeout=14) if "result" in accepted else {}
            assert "error" in bad, "Invalid raster unexpectedly admitted"
            sandbox.shutdown()
            attachment_files = []
            for path in (root / "dsh").rglob("*"):
                if path.is_file() and path.stat().st_size < 4096:
                    with path.open("rb") as stream:
                        if stream.read(8) == b"\x89PNG\r\n\x1a\n":
                            attachment_files.append(path.stat().st_size)
            data = {"dsh_version": package["version"], "mock_route_model_id": model, "fixture_pixels": [2, 2], "input_bytes": len(png),
                    "input_sha256": sha256(png).hexdigest(), "invalid_raster_rpc_code": bad["error"]["code"],
                    "prompt_admitted": bool(accepted.get("result", {}).get("messageId")),
                    "prompt_rpc_code": accepted.get("error", {}).get("code"),
                    "wait_result": result.get("result"), "wait_rpc_code": result.get("error", {}).get("code"),
                    "loopback_requests": endpoint.images, "other_mock_requests": endpoint.other_requests,
                    "persisted_png_byte_counts": sorted(attachment_files)}
    expected_images = 1 if model == "deepseek-flash" else 0
    assert data["prompt_admitted"] and data["wait_result"] == {}, data
    assert [row["image_blocks"] for row in data["loopback_requests"]] == [expected_images], data
    assert data["loopback_requests"][0]["base64_image_sha256"] == [data["input_sha256"]] * expected_images, data
    assert data["persisted_png_byte_counts"] == [len(png)] and not root.exists(), data
    data["isolated_fixture_directory_removed"] = True
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--node", required=True)
    cli.add_argument("--dsh", required=True, type=Path)
    args = cli.parse_args()
    print(json.dumps([probe(args.node, args.dsh.resolve(), model)
                      for model in ("deepseek-v4-flash", "deepseek-flash")], indent=2, sort_keys=True))
