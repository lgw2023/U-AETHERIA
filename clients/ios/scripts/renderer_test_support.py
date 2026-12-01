"""Ephemeral renderer fixtures and private Simulator xctestrun injection."""

from contextlib import contextmanager, ExitStack
import base64
import copy
from pathlib import Path
import plistlib
import tempfile

from renderer_bridge import prepare_resources, serve


@contextmanager
def synthetic_bridges():
    """Keep both read-only bridges alive only for the native test invocation."""
    with ExitStack() as stack:
        values = {}
        for name, fault in (("AETHERIA_RENDERER_URL", "none"),
                            ("AETHERIA_RENDERER_FAILURE_URL", "load-failed")):
            resources = stack.enter_context(prepare_resources(source="synthetic", fault=fault))
            connection = stack.enter_context(serve(resources))
            values[name] = connection["base_url"]
        yield values


def inject_test_environment(document, values):
    """Support Xcode's legacy and version-2 test-run plists without changing paths."""
    result = copy.deepcopy(document)
    if "TestConfigurations" in result:
        candidates = [target
                      for configuration in result["TestConfigurations"]
                      for target in configuration.get("TestTargets", [])
                      if target.get("BlueprintName") == "AetheriaPreviewUITests"]
    else:
        target = result.get("AetheriaPreviewUITests")
        candidates = [target] if isinstance(target, dict) else []
    if not candidates:
        raise ValueError("No AetheriaPreviewUITests target in the generated xctestrun.")
    # A literal http:// URL is rewritten as http:/ when Xcode expands test paths.
    # IOS-04/05 also supply ASCII JSON configurations through this envelope;
    # the independent history bridge stays separate from normal/drop fixtures.
    encoded = {name + "_BASE64": base64.b64encode(url.encode("ascii")).decode("ascii")
               for name, url in values.items()}
    for target in candidates:
        target["PreferredScreenCaptureFormat"] = "screenshots"
        # Xcode launches the UI test runner as the test host. Preserve all of its
        # generated injection/library settings and add only fixture configuration.
        for key in ("EnvironmentVariables", "TestingEnvironmentVariables"):
            environment = target.setdefault(key, {})
            if not isinstance(environment, dict):
                raise ValueError("Invalid test-run environment dictionary.")
            environment.update(encoded)
    return result


@contextmanager
def renderer_test_run(products, values):
    """Do not persist capability URLs in the evidence index or original plist."""
    products = Path(products)
    inputs = [path for path in products.glob("*.xctestrun")
              if not path.name.startswith("ios02-runtime-")]
    if len(inputs) != 1:
        raise ValueError("Expected one generated Simulator xctestrun in Build/Products.")
    document = plistlib.loads(inputs[0].read_bytes())
    patched = inject_test_environment(document, values)
    # Stay in the original directory: __TESTROOT__ paths must keep their meaning.
    with tempfile.NamedTemporaryFile(prefix="ios02-runtime-", suffix=".xctestrun",
                                     dir=products, delete=False) as stream:
        path = Path(stream.name)
        try:
            plistlib.dump(patched, stream)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)
