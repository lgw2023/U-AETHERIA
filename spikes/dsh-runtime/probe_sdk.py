"""Smoke the public Python SDK and its version-matched bundled runtime."""
from importlib.metadata import version
import json
import os
from pathlib import Path
import tempfile

from isolation import isolated_env
from probe_dsh import MODEL, check, provider

SDK_VERSION = "0.2.2rc2"


def main():
    with tempfile.TemporaryDirectory(prefix="aetheria-dsh-sdk-") as temp:
        root = Path(temp).resolve()
        environment = isolated_env(root)
        os.environ.clear()
        os.environ.update(environment)
        # The SDK merges the caller's environment into its runtime environment.
        # Import and launch only after replacing the CLI process environment.
        from deepseek_harness import DeepSeekHarness

        sdk = version("deepseek-harness-sdk")
        runtime = version("deepseek-harness-runtime-bin")
        check(sdk == runtime == SDK_VERSION, "unexpected SDK or runtime package version")
        with provider("sdk") as endpoint, DeepSeekHarness(
            dsh_home=environment["DSH_HOME"], cwd=str(root / "workspace"),
            provider="deepseek-official", model=MODEL, base_url=endpoint.url, api_key=endpoint.key,
            initialize_timeout_seconds=15, request_timeout_seconds=10, shutdown_timeout_seconds=5,
        ) as harness:
            result = harness.run("Synthetic SDK smoke", session_id="sdk-smoke")
            check(result.finish_reason == "completed" and result.final_response == "first second",
                  "unexpected SDK completion")
            check(len(endpoint.observed) == 1, "unexpected provider request count")
        print(json.dumps({"sdk": sdk, "runtime": runtime, "completion": "passed"}, sort_keys=True))


if __name__ == "__main__":
    main()
