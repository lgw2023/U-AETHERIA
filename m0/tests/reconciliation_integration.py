"""macOS regression for the old-Session cursor and the M0.1 recovery cases."""
import argparse
import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from uuid import uuid4

from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.wire import ProtocolError
from m0.tests.context_integration import context_report, count_effects
from m0.tests.integration import check, host, state, submit
from m0.tests.provider import provider


async def cold_pages(root, config):
    with provider() as endpoint:
        async with host(root, endpoint, config) as (_, initial):
            await submit(root, "multi", "tool-batch:batch-a,batch-b")
            multi = await state(root, "multi", "completed")
            await submit(root, "failed", "fail-request")
            failed = await state(root, "failed", "failed")
            context = initial["context"]
            check(context["route"] == {"provider": "deepseek-official", "model": "deepseek-v4-flash"}
                  and context["budget_policy"] == "ascii-json-bytes-v1" and context["tokenizer"] is None,
                  "runtime budget metadata mislabeled")
        before = count_effects(root)
        requests_before = endpoint.requested.copy()
        runtime = SimpleNamespace(node=config.node.resolve(), dsh=config.dsh.resolve(), state=root,
                                  fixture_faults=False, provider_port=endpoint.server_port)
        targets = [{"messageId": saved["message"], "turn": saved["turn"], "terminal": True}
                   for saved in (multi, failed)]
        targets.extend({"messageId": f"missing-{index}", "turn": None, "terminal": True} for index in range(25))
        async with DSHAdapter.open(runtime, "m0-" + uuid4().hex) as adapter:
            try:
                _ = [row async for row in adapter.reconcile_session(adapter.session, targets)]
            except ProtocolError as error:
                check(str(error) == "request_rejected", "unexpected current-session error")
            else:
                raise AssertionError("cold cursor allowed the current session")

            async def query():
                return [row async for row in adapter.reconcile_session(multi["session"], targets)]

            first = await query()
            check(await query() == first, "repeated cold read changed native evidence")
        completed, failure, *missing = first
        check(completed["state"] == "known" and completed["kind"] == "completed"
              and completed["messages"], "completed turn evidence missing")
        check(failure["state"] == "known" and not failure["messages"], "failed turn evidence missing")
        tools = [(row["callId"], row["receipt"]["state"]) for row in completed["toolCalls"]]
        check(tools == [("batch-a", "succeeded"), ("batch-b", "succeeded")], "multi-call evidence missing")
        check(len(missing) == 25 and all(row["state"] == "unknown" for row in missing), "bad absent evidence")
        check(count_effects(root) == before == ["batch-a", "batch-b"], "cold read re-executed a tool")
        check(endpoint.requested == requests_before, "cold read invoked the provider")
    return {"requests_per_query": len(targets), "known_turns": 2, "missing_turns": len(missing),
            "successful_receipts": len(tools), "identical_queries": 2,
            "current_session_rejected": True,
            "provider_reinvoked": False, "historical_tool_replayed": False,
            "runtime_budget_policy": context["budget_policy"], "runtime_tokenizer": context["tokenizer"]}


async def run(config):
    with tempfile.TemporaryDirectory(prefix="aeth-m02-", dir="/tmp") as folder:
        root = Path(folder)
        report = await context_report(root, config)
        report["cold_pages"] = await cold_pages(root / "pages", config)
        print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--dsh", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
