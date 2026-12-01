import base64
import copy
import json
from pathlib import Path
import plistlib
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from renderer_test_support import inject_test_environment, renderer_test_run, synthetic_bridges


class TestRunnerFixtureTests(unittest.TestCase):
    values = {"AETHERIA_RENDERER_URL": "http://127.0.0.1:1234/" + "a" * 32 + "/",
              "AETHERIA_RENDERER_FAILURE_URL": "http://127.0.0.1:5678/" + "b" * 32 + "/"}

    def test_version_two_preserves_generated_paths_and_other_targets(self):
        target = {"BlueprintName": "AetheriaPreviewUITests",
                  "TestBundlePath": "__TESTROOT__/Runner.app/PlugIns/Tests.xctest",
                  "TestingEnvironmentVariables": {"DYLD_INSERT_LIBRARIES": "fixture.dylib"},
                  "EnvironmentVariables": {"UNCHANGED": "yes"}}
        other = {"BlueprintName": "UnrelatedTests", "EnvironmentVariables": {"keep": "value"}}
        document = {"TestConfigurations": [{"TestTargets": [target, other]}],
                    "__xctestrun_metadata__": {"FormatVersion": 2}}
        original = copy.deepcopy(document)
        result = inject_test_environment(document, self.values)
        actual = result["TestConfigurations"][0]["TestTargets"][0]
        self.assertEqual(actual["TestBundlePath"], target["TestBundlePath"])
        self.assertEqual(actual["TestingEnvironmentVariables"]["DYLD_INSERT_LIBRARIES"], "fixture.dylib")
        self.assertEqual(actual["EnvironmentVariables"]["UNCHANGED"], "yes")
        for key in ("EnvironmentVariables", "TestingEnvironmentVariables"):
            for name, value in self.values.items():
                self.assertNotIn(name, actual[key])
                self.assertEqual(base64.b64decode(actual[key][name + "_BASE64"], validate=True).decode(), value)
        self.assertEqual(result["TestConfigurations"][0]["TestTargets"][1], other)
        self.assertEqual(document, original)

    def test_legacy_run_format_receives_fixture_environment(self):
        result = inject_test_environment({"AetheriaPreviewUITests": {}}, self.values)
        environment = result["AetheriaPreviewUITests"]["EnvironmentVariables"]
        self.assertEqual({name + "_BASE64" for name in self.values}, set(environment))
        for name, url in self.values.items():
            self.assertEqual(base64.b64decode(environment[name + "_BASE64"], validate=True).decode(), url)

    def test_core_configuration_round_trips_without_rewriting_or_leaking_into_original(self):
        payload = json.dumps({"base_url": "http://127.0.0.1:23456", "token": "fixture-" + "x" * 32,
                              "bridge_id": "fixture-" + "y" * 32}, ensure_ascii=True)
        original = {"AetheriaPreviewUITests": {"TestHostPath": "__TESTROOT__/Runner.app"}}
        names = ("AETHERIA_CORE_CONFIG", "AETHERIA_CORE_DROP_CONFIG", "AETHERIA_CORE_HISTORY_CONFIG",
                 "AETHERIA_CORE_SEARCH_CONFIG", "AETHERIA_CORE_CONVERSATIONS_CONFIG",
                 "AETHERIA_CORE_CONVERSATIONS_DROP_CONFIG", "AETHERIA_CORE_CONVERSATIONS_FIXTURE",
                 "AETHERIA_CORE_CONVERSATIONS_DROP_FIXTURE")
        result = inject_test_environment(original, {name: payload for name in names})
        for name in names:
            encoded = result["AetheriaPreviewUITests"]["EnvironmentVariables"][name + "_BASE64"]
            self.assertEqual(base64.b64decode(encoded, validate=True).decode("ascii"), payload)
        self.assertNotIn("EnvironmentVariables", original["AetheriaPreviewUITests"])

    def test_missing_or_malformed_target_fails_instead_of_silent_skip(self):
        for document in ({}, {"TestConfigurations": [{"TestTargets": []}]},
                         {"AetheriaPreviewUITests": {"EnvironmentVariables": "invalid"}}):
            with self.subTest(document=document), self.assertRaises(ValueError):
                inject_test_environment(document, self.values)

    def test_runtime_plist_is_private_beside_original_and_removed_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            products = Path(directory)
            original = products / "AetheriaPreview_iphonesimulator.xctestrun"
            data = plistlib.dumps({"AetheriaPreviewUITests": {"TestHostPath": "__TESTROOT__/Runner.app"}})
            original.write_bytes(data)
            with self.assertRaisesRegex(RuntimeError, "test failure"):
                with renderer_test_run(products, self.values) as runtime:
                    self.assertEqual(runtime.parent, original.parent)
                    self.assertEqual(stat.S_IMODE(runtime.stat().st_mode), 0o600)
                    self.assertNotIn(b"AETHERIA_RENDERER_URL", original.read_bytes())
                    self.assertIn(b"AETHERIA_RENDERER_URL", runtime.read_bytes())
                    raise RuntimeError("test failure")
            self.assertFalse(runtime.exists())
            self.assertEqual(original.read_bytes(), data)

    def test_ambiguous_generated_run_files_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            products = Path(directory)
            for name in ("one.xctestrun", "two.xctestrun"):
                (products / name).write_bytes(plistlib.dumps({"AetheriaPreviewUITests": {}}))
            with self.assertRaises(ValueError), renderer_test_run(products, self.values):
                self.fail("ambiguous test run should not start")

    def test_two_live_bridges_have_distinct_faults_and_close_after_context(self):
        import json
        from urllib.error import URLError
        from urllib.request import urlopen
        with synthetic_bridges() as values:
            self.assertEqual(set(values), set(self.values))
            self.assertNotEqual(*values.values())
            for name, fault in (("AETHERIA_RENDERER_URL", "none"),
                                ("AETHERIA_RENDERER_FAILURE_URL", "load-failed")):
                with urlopen(values[name] + "config.json", timeout=2) as response:
                    self.assertEqual(json.load(response)["fixture_fault"], fault)
        for url in values.values():
            with self.assertRaises((URLError, OSError)):
                urlopen(url + "config.json", timeout=1)


if __name__ == "__main__":
    unittest.main()
