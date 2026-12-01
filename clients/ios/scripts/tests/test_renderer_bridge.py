"""Contract tests for the IOS-02 read-only capability bridge; synthetic inputs only."""

import http.client
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from urllib.parse import urlsplit


SCRIPT = Path(__file__).resolve().parents[1] / "renderer_bridge.py"
spec = importlib.util.spec_from_file_location("ios_renderer_bridge", SCRIPT)
bridge = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = bridge
spec.loader.exec_module(bridge)


class RendererBridgeTests(unittest.TestCase):
    def setUp(self):
        self.resources = bridge.prepare_resources()
        self.prepared = self.resources.__enter__()
        self.server = bridge.serve(self.prepared)
        self.record = self.server.__enter__()
        self.url = urlsplit(self.record["base_url"])

    def tearDown(self):
        self.server.__exit__(None, None, None)
        self.resources.__exit__(None, None, None)

    def request(self, key="config.json", *, path=None, headers=None, method="GET"):
        connection = http.client.HTTPConnection("127.0.0.1", self.url.port, timeout=3)
        try:
            connection.request(method, path if path is not None else self.url.path + key,
                               headers=headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_loopback_capability_and_synthetic_inventory(self):
        self.assertEqual(self.url.hostname, "127.0.0.1")
        self.assertRegex(self.url.path, r"^/[A-Za-z0-9_-]{32}/$")
        status, headers, data = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["source"], "synthetic")
        self.assertEqual(json.loads(data)["packages"], {})
        self.assertNotIn("base_url", json.loads(data))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertNotIn("Access-Control-Allow-Origin", headers)

    def test_no_vendor_runtime_requested_or_served_without_model(self):
        status, _, html = self.request("host.html?generation=1&mode=animated")
        self.assertEqual(status, 200)
        self.assertNotIn(b'<script src="lib/', html)
        self.assertIn(b'coordinator.js', html)
        self.assertEqual(self.request("lib/pixi.min.js")[0], 404)
        self.assertEqual(self.request("portrait")[0], 404)

    def test_wrong_host_origin_referrer_site_and_token_are_rejected(self):
        for headers in [
            {"Host": "localhost:" + str(self.url.port)},
            {"Host": "evil.example"}, {"Origin": "https://evil.example"},
            {"Origin": "null"}, {"Referer": "https://evil.example/"},
            {"Referer": "http://127.0.0.1:" + str(self.url.port) + "/other/host.html"},
            {"Sec-Fetch-Site": "cross-site"}
        ]:
            self.assertEqual(self.request(headers=headers)[0], 404, headers)
        wrong_suffix = "y" if self.url.path.endswith("x/") else "x"
        wrong_token_path = self.url.path[:-2] + wrong_suffix + "/config.json"
        for path in ["/config.json", "/incorrect/config.json", wrong_token_path]:
            self.assertEqual(self.request(path=path)[0], 404)
        allowed = {"Origin": "http://" + self.url.netloc,
                   "Referer": self.record["base_url"] + "host.html?generation=1&mode=static"}
        self.assertEqual(self.request(headers=allowed)[0], 200)

    def test_paths_queries_and_unlisted_mac_routes_cannot_escape(self):
        for key in ["../config.json", "%2e%2e/config.json", "asset/1/p/../../config.json",
                    "asset%2f1/p/member", "a%5cb", "config.json%00", "/config.json",
                    "config.json?path=/etc/passwd", "chat_submit", "intent", "frame",
                    "pet.html", "index.html", "file:///etc/passwd"]:
            self.assertEqual(self.request(key)[0], 404, key)

    def test_all_write_methods_are_denied(self):
        for method in ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"]:
            status, headers, _ = self.request("frame", method=method)
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET, HEAD")
        status, _, body = self.request(method="HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")

    def test_asset_members_require_exact_package_path_and_positive_serial(self):
        data = b"synthetic immutable member"
        prepared = bridge.Prepared("model", {}, {"hiyori": {"texture.png": (data, "image/png")}}, {})
        with bridge.serve(prepared) as record:
            url = urlsplit(record["base_url"])
            for suffix, expected in [("asset/1/hiyori/texture.png", 200),
                                     ("asset/99/hiyori/texture.png", 200),
                                     ("asset/0/hiyori/texture.png", 404),
                                     ("asset/x/hiyori/texture.png", 404),
                                     ("asset/1/other/texture.png", 404),
                                     ("asset/1/hiyori/missing.png", 404),
                                     ("asset/1/hiyori/../texture.png", 404)]:
                connection = http.client.HTTPConnection(url.hostname, url.port, timeout=3)
                try:
                    connection.request("GET", url.path + suffix)
                    response = connection.getresponse()
                    self.assertEqual(response.status, expected, suffix)
                    body = response.read()
                    if expected == 200:
                        self.assertEqual(body, data)
                finally:
                    connection.close()

    def test_unapproved_or_incomplete_source_inputs_fail_before_loading(self):
        invalid = [dict(source="remote"), dict(source="model"),
                   dict(source="synthetic", libs=Path("private")),
                   dict(source="model", model=Path("YUI.model3.json"), libs=Path("private")),
                   dict(source="portrait", fault="empty-frame"),
                   dict(source="synthetic", delay_ms=30001),
                   dict(source="synthetic", art_pack=Path("private"))]
        for arguments in invalid:
            with self.assertRaises(bridge.BridgeInputError):
                with bridge.prepare_resources(**arguments):
                    self.fail("invalid source accepted")

    def test_corrupt_known_portrait_is_rejected_without_printing_its_path(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            # Deliberately invalid synthetic bytes at the known, pinned source path.
            location = source / "03_透明动作_深海工坊/DeepSeek/待机/01_站立待机.png"
            location.parent.mkdir(parents=True)
            location.write_bytes(b"synthetic invalid portrait")
            with self.assertLogs(level="WARNING") as logs:
                with self.assertRaises(bridge.BridgeInputError):
                    with bridge.prepare_resources(source="portrait", art_pack=source):
                        self.fail("corrupt portrait accepted")
            self.assertNotIn(directory, "\n".join(logs.output))
            self.assertNotIn("01_站立待机.png", "\n".join(logs.output))

    def test_prepared_manifest_is_unchanged_by_http_requests(self):
        before = json.dumps(self.prepared.config, sort_keys=True)
        for key in ["config.json", "host.html?generation=5&mode=static", "host.js", "renderer.js"]:
            self.assertEqual(self.request(key)[0], 200)
        self.assertEqual(json.dumps(self.prepared.config, sort_keys=True), before)
        self.assertEqual(self.prepared.packages, {})


class PrivateLifecycleTests(unittest.TestCase):
    def test_preparation_directory_is_removed_after_exit(self):
        with bridge.prepare_resources() as prepared:
            temporary = prepared.cache_root.parent
            self.assertTrue(temporary.is_dir())
        self.assertFalse(temporary.exists())

    def test_connection_file_is_private_exclusive_and_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "connection.json"
            record = {"base_url": "http://127.0.0.1:1234/local-only-token/", "source": "synthetic", "pid": 1}
            with bridge.connection_record(path, record):
                self.assertEqual(json.loads(path.read_text()), record)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                with self.assertRaises(FileExistsError):
                    with bridge.connection_record(path, record):
                        pass
            self.assertFalse(path.exists())

    def test_cleanup_does_not_delete_a_replacement_connection_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "connection.json"
            replacement = Path(directory) / "replacement.json"
            replacement.write_text("replacement")
            with bridge.connection_record(path, {"source": "synthetic"}):
                os.replace(replacement, path)
            self.assertEqual(path.read_text(), "replacement")


if __name__ == "__main__":
    unittest.main()
