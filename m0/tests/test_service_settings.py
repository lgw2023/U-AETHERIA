"""Fault boundaries, authority and admission accounting for controlled runtime switches."""
import asyncio
from contextlib import closing
import json
from uuid import uuid4
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from aetheria_m0.__main__ import parser
from aetheria_m0.adapters import MockAdapter
from aetheria_m0.core import Core
from aetheria_m0.credential_binding import BINDING, GENERATION, SELECTION, REVIEWED_REVISION, target
from aetheria_m0.identity import Rejected
from aetheria_m0.live import BASE_CATEGORIES, read_route
from aetheria_m0.service_settings import document
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import new_conversation


class SettingsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.dbfile = self.root / "core.sqlite"
        self.enterContext(patch.dict(os.environ, AETHERIA_TEST_KEY="synthetic"))
        self.enterContext(patch("aetheria_m0.core.DSHAdapter.open", new=MockAdapter.open))
        self.config = parser().parse_args(["--state", str(self.root), "_core", "--adapter", "live"])
        self.store = Store(self.dbfile)
        self.addCleanup(self.store.close)
        self.draft = dict(service="本机测试", endpoint="http://127.0.0.1:2020/v1", model="deepseek-flash",
                          version=2, reply_schema="natural_chat_v1", role_schema="semantic_roles_v1",
                          provider="deepseek-official", credential_ref="AETHERIA_TEST_KEY", data_categories=BASE_CATEGORIES,
                          max_calls=2, max_output_tokens=90)
        await self.boot()

    async def boot(self):
        self.core = Core(self.config, self.store)
        from aetheria_m0.model_gateway import ModelGateway
        self.core.gateway = ModelGateway()
        self.addAsyncCleanup(self.core.gateway.close)
        self.core.schema = self.core.schema_v2 = True
        self.service = self.core.settings
        self.service.boot()
        if self.service.transition:
            await self.service.transition
        if self.core.runtime:
            await self.core.runtime_started.wait()

    async def stop(self):
        if self.service.transition:
            await self.service.transition
        if self.core.runtime:
            self.core.runtime.cancel()
            await asyncio.gather(self.core.runtime, return_exceptions=True)

    async def asyncTearDown(self):
        await self.stop()

    async def service_call(self, method, **fields):
        return await self.core.command(dict(method=method, **self.service.scope, **fields))

    async def review(self, key="r", **overrides):
        revision = self.service.status()["revision"]
        body = dict(draft={**self.draft, **overrides}, expected_revision=revision, request_key=key)
        review = await self.service_call("service_review", **body)
        self.assertEqual(review["review"]["messages_url"], body["draft"]["endpoint"].removesuffix("/v1") + "/v1/messages")
        return {**body, "review_key":key, "request_key":"apply-"+key}

    async def change(self, method, fields):
        result = await self.service_call(method, **fields)
        self.assertEqual(result["state"], "applying")
        await self.service.transition
        return await self.service_call("service_receipt", request_key=fields["request_key"])

    async def test_conflicts_replay_and_quota_survive_restart(self):
        a = await self.review()
        peer = await self.review("peer")
        enabled = await self.change("service_apply", a)
        self.assertEqual(enabled["state"], "applied")
        with self.assertRaisesRegex(Rejected,"version_conflict"):
            await self.service_call("service_apply", **peer)
        revision = self.service.status()["revision"]
        rejected = await self.service_call("service_receipt", request_key=peer["request_key"])
        self.assertEqual(rejected["reason"],"version_conflict")
        with self.assertRaisesRegex(Rejected,"id_conflict"):
            await self.service_call("service_disable",request_key=peer["request_key"],expected_revision=revision)
        self.assertEqual(self.service.status()["revision"],revision)
        _, scope = new_conversation(self.store)
        for i in range(2):
            fields = dict(method="submit", operation=f"op-{i}", text="hold", **scope._asdict())
            await self.core.command(fields)
            await self.core.command(fields)
        disable = dict(expected_revision=self.service.status()["revision"], request_key="off")
        await self.change("service_disable",disable)
        self.assertEqual(await self.service_call("service_apply", **a), enabled)
        self.assertEqual(self.service.status()["state"], "disabled")
        with self.assertRaisesRegex(Rejected,"id_conflict"):
            await self.service_call("service_disable", **{**disable,"request_key":a["request_key"]})
        with self.assertRaisesRegex(Rejected,"id_conflict"):
            await self.service_call("service_apply", **{**a,"expected_revision":"other"})
        await self.stop()
        await self.boot()
        self.assertEqual(await self.service_call("service_apply", **a), enabled)
        await self.change("service_apply", await self.review("b", service="B"))
        self.assertEqual(self.service.status()["applied"]["remaining_calls"],2)
        await self.change("service_apply", await self.review("a-again"))
        await self.stop()
        await self.boot()
        self.assertFalse(self.service.status()["can_send"])
        self.assertEqual(self.service.status()["applied"]["used_calls"],2)
        with self.assertRaisesRegex(Rejected,"live_budget_exhausted"):
            await self.core.command({**fields,"operation":"over"})
        for i in range(2):
            self.assertEqual(self.store.get(f"op-{i}")["turn_state"], "cancelled")

    async def test_keychain_scope_revision_and_accounting(self):
        binding = target(self.service.scope, self.draft)
        self.enterContext(patch.dict(os.environ, {BINDING:json.dumps(binding), GENERATION:uuid4().hex,
                         SELECTION:"selection-1", REVIEWED_REVISION:self.service.status()["revision"]}))
        old = await self.review("pre-replacement")
        os.environ[GENERATION] = uuid4().hex
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            await self.service_call("service_apply", **old)

        for n, address in enumerate(("http://127.0.0.1:2021/v1", "http://127.0.0.1:2020/other")):
            other = await self.review(f"other-{n}", endpoint=address)
            with self.assertRaisesRegex(Rejected, "credential_missing"):
                await self.service_call("service_apply", **other)
        for field in ("owner_id", "host_id"):
            os.environ[BINDING] = json.dumps({**binding, field:uuid4().hex})
            other = await self.review("other-"+field)
            with self.assertRaisesRegex(Rejected, "credential_missing"):
                await self.service_call("service_apply", **other)
        os.environ[BINDING] = json.dumps(binding)
        args = await self.review("current")
        await self.stop()
        await self.boot()
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            await self.service_call("service_apply", **args)
        await self.change("service_apply", await self.review("enable"))
        self.assertTrue(self.service.status()["can_send"])
        await self.stop()
        await self.boot()
        self.assertTrue(self.service.status()["can_send"])
        await self.stop()
        # Simulate a different selection/Host applying a new revision while disconnected.
        os.environ[SELECTION] = "other-session"
        await self.boot()
        self.assertEqual(self.service.status()["state"], "configuration_changed")
        self.assertIsNone(self.core.backend)
        self.assertFalse(self.service.status()["can_send"])

    async def test_drift_failure_and_explicit_recovery(self):
        a = await self.review()
        path = self.root/"live-route.json"
        path.write_bytes(document(self.draft)[0])
        with self.assertRaisesRegex(Rejected,"version_conflict"):
            await self.service_call("service_apply", **a)
        for name in ("mkstemp", "replace"):
            target = "tempfile.mkstemp" if name == "mkstemp" else "os.replace"
            args = await self.review(name)
            with patch("aetheria_m0.service_settings."+target, side_effect=OSError):
                failed = await self.change("service_apply", args)
            self.assertEqual(failed["reason"], "persistence_failed")
            self.assertFalse(self.service.status()["can_send"])
            self.assertEqual(read_route(self.root).state, "disabled")
        args = await self.review("missing", credential_ref="AETHERIA_MISSING_KEY")
        failed = await self.change("service_apply", args)
        self.assertEqual(failed["reason"], "credential_missing")
        self.assertFalse(self.service.status()["applied"]["credential_available"])
        await self.change("service_apply", await self.review("explicit"))
        path.write_bytes(document({**self.draft,"service":"externally-edited"})[0])
        self.assertEqual(self.service.status()["state"],"configuration_changed")
        await self.stop()
        await self.boot()
        self.assertFalse(self.service.status()["can_send"])
        self.assertIsNone(self.core.backend)

    async def test_receipt_failure_before_and_after_runtime(self):
        args = await self.review()
        with patch.object(self.service,"record",side_effect=sqlite3.OperationalError):
            with self.assertRaisesRegex(Rejected,"persistence_failed"):
                await self.service_call("service_apply",**args)
        self.assertFalse((self.root/"live-route.json").exists())
        with patch.object(self.service,"finish",side_effect=sqlite3.OperationalError):
            await self.service_call("service_apply",**args)
            await self.service.transition
            self.assertIsNotNone(self.service.deferred_receipt)
            self.assertFalse(self.service.status()["can_send"])
        backend = self.core.backend
        self.assertEqual((await self.service_call("service_apply",**args))["state"],"applied")
        self.assertIs(self.core.backend,backend)

    async def test_cold_pending_before_or_after_file_publication(self):
        for published in (False,True):
            args = await self.review(str(published))
            await self.service_call("service_apply", **args)
            # Interrupt before the async worker gets its first execution slot.
            self.service.transition.cancel()
            await asyncio.gather(self.service.transition, return_exceptions=True)
            self.service.transition = None
            await self.stop()
            if published:
                _, draft = document(self.draft)
                (self.root/"live-route.json").write_bytes(document(self.draft,True,draft.grant)[0])
            await self.boot()
            receipt = await self.service_call("service_apply", **args)
            self.assertEqual(receipt["state"], "applied" if published else "failed")
            self.assertEqual(self.service.status()["can_send"],published)
            self.assertEqual(self.store.queued(), 0)

    def test_v10_upgrade_rolls_back_failed_migration(self):
        path = self.root/"old.sqlite"
        with patch("aetheria_m0.store.VERSION",10), closing(Store(path)) as old:
            owner = old.identity.owner_id
        with patch.object(Path,"read_text",return_value="CREATE TABLE partial(x); INSERT INTO absent VALUES (1);"):
            with self.assertRaises(sqlite3.OperationalError):
                Store(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],10)
            self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE name='partial'").fetchall())
        with closing(Store(path)) as upgraded:
            self.assertEqual(upgraded.identity.owner_id,owner)
            self.assertEqual(upgraded.db.execute("SELECT count(*) FROM service_operations").fetchone()[0],0)
