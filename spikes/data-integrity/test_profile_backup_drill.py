#!/usr/bin/env python3
"""D34 完整个人资料备份与隔离恢复专项测试（仅合成 v25 资料与合成资源替身）。"""
from __future__ import annotations

import copy
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import profile_backup_drill as h  # noqa: E402
import app_schema_audit_drill as d32  # noqa: E402


class ProfileBackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = d32.Workspace.create()
        self.addCleanup(self._cleanup_ws, self.ws)

    def _cleanup_ws(self, ws) -> None:
        try:
            if os.path.lexists(ws.root):
                ws.cleanup()
        except Exception:
            pass

    def _new_ws(self):
        ws = d32.Workspace.create()
        self.addCleanup(self._cleanup_ws, ws)
        return ws

    def _fixture(self, ws=None, runtime: bool = False):
        ws = ws or self.ws
        return h.create_profile_fixture(ws, runtime=runtime)

    def _backup(self, ws=None, name: str = "b-main", runtime: bool = False, **kwargs):
        ws = ws or self.ws
        if not (ws.root / "source_resources").exists():
            self._fixture(ws, runtime=runtime)
        return h.create_profile_backup(ws, name, **kwargs)

    def _clone(self, ws, base: str, variant: str) -> Path:
        return h._clone_variant(ws, base, variant)

    def _assert_restore_rejected_clean(self, ws, archive_name: str, restore_name: str, **kwargs):
        with self.assertRaises(h.ProfileBackupError):
            h.restore_profile_archive(ws, archive_name, restore_name, **kwargs)
        self.assertFalse(os.path.lexists(ws.db_root / f"{restore_name}.sqlite3"))
        self.assertFalse(os.path.lexists(ws.root / "restored_resources" / restore_name))
        self.assertEqual(list(ws.db_root.glob("srest-*.sqlite3")), [])

    # 1
    def test_reference_manifest_static_contract_and_structure_counts(self) -> None:
        ref = h.verify_reference()
        self.assertTrue(ref["ok"], ref["issues"])
        self.assertTrue(ref["manifest_sha256_verified"])
        self.assertTrue(ref["d32_reference_ok"])
        self.assertTrue(ref["production_asset_tables_absent"])
        self.assertEqual(ref["a_line_commit"], h.A_LINE_COMMIT)
        self.assertEqual(ref["store_version"], 25)
        self.assertEqual(ref["schema_files_verified"], 27)
        self.assertEqual(ref["contract_files_verified"], 10)
        self.assertEqual(ref["a_line_contract_files_verified"], 3)
        self.assertEqual(ref["a_line_contract_checks_verified"], 8)
        self.assertTrue(ref["a_line_contract_anchors_verified"])
        manifest = h.load_reference_manifest()
        self.assertEqual(manifest["a_line_commit"], "e04de671fca0961a0f0e6965db975058d27978b7")
        self.assertEqual(manifest["a94_schema_commit"], "ba770e6bdaa7450894c1a955e8fd58af5f41fa7e")
        self.assertEqual(manifest["v25_user_table_count"], 97)
        self.assertEqual(manifest["v25_total_table_count_with_sqlite_sequence"], 98)
        self.assertFalse(manifest["production_asset_tables_in_001_025"])
        self.assertIn("001_025_have_no_production_assetpackage_or_assetfile_tables", manifest["gaps"])
        self.assertIn(
            "a_line_core_identity_outfits_contract_verified_only_from_e04_commit_current_worktree_core_differs",
            manifest["gaps"],
        )
        self.assertIn(
            "a_line_outfit_routes_include_logical_and_non_ascii_paths_d34_only_synthetic_relative_mapping_no_real_assets",
            manifest["gaps"],
        )
        self.assertIn(
            "a_line_historical_active_binding_generation_may_lag_pet_outfits_generation_and_leases_are_not_reactivated",
            manifest["gaps"],
        )
        self.assertIn("not_implemented", manifest["encryption_status"])
        # 固定 A 线 core/identity/outfits 契约：仅按 e04 git 对象取证，不依赖本 D 分支工作树
        self.assertEqual(
            set(manifest["a_line_contract_files_sha256"]),
            {"aetheria_m0/core.py", "aetheria_m0/identity.py", "aetheria_m0/outfits.py"},
        )
        self.assertEqual(
            manifest["a_line_contract_files_sha256"]["aetheria_m0/core.py"],
            "446f0d3a3364c0c977ad0b258b8cc01a49f71a018b61a0150a6f525b7abf7f95",
        )
        facts = manifest["a_line_static_facts"]
        self.assertEqual(facts["core_epoch_format"], "uuid4_hex_32_lowercase")
        self.assertEqual(facts["lease_format"], "uuid4_hex_32_lowercase")
        self.assertEqual(facts["selection_id_format"], "uuid4_hex_32_lowercase")
        self.assertEqual(facts["outfit_profile"], "desktop-pet")
        self.assertEqual(
            facts["outfit_package_fields"],
            ["outfit_id", "package_id", "package_version", "digest", "entry_route", "mapping_version"],
        )
        self.assertTrue(facts["routes_include_logical_non_file_routes"])
        self.assertTrue(facts["routes_include_non_ascii_paths"])
        self.assertTrue(facts["historical_active_binding_generation_may_be_less_than_current_generation"])
        self.assertTrue(facts["d34_synthetic_mapping_only"])
        # 实际 e04 锚点静态核对：core.py:90-92、identity.new_id、outfits 字段/代际/路由语义
        blobs = {
            rel: h._git_show_bytes(rel) for rel in manifest["a_line_contract_files_sha256"]
        }
        checks = h._verify_a_line_contract_anchors(manifest, blobs)
        self.assertEqual(set(checks), set(manifest["a_line_contract_checks"]))
        self.assertTrue(all(checks.values()), checks)
        bad_core = blobs["aetheria_m0/core.py"].replace(
            b"self.generation = uuid.uuid4().hex", b"self.generation = 1", 1
        )
        bad_checks = h._verify_a_line_contract_anchors(
            manifest, {**blobs, "aetheria_m0/core.py": bad_core}
        )
        self.assertFalse(bad_checks["core_generation_lines_90_92_uuid4_hex"])
        outfits_text = blobs["aetheria_m0/outfits.py"].decode("utf-8")
        ascii_only = "".join(ch if ord(ch) < 128 else "x" for ch in outfits_text)
        bad_routes = ascii_only.encode("utf-8")
        bad_route_checks = h._verify_a_line_contract_anchors(
            manifest, {**blobs, "aetheria_m0/outfits.py": bad_routes}
        )
        self.assertFalse(bad_route_checks["outfits_routes_logical_and_non_ascii"])
        # 参考清单字节漂移拒绝
        tampered = self.ws.root / "tampered-reference.json"
        tampered.write_bytes(h.REFERENCE_MANIFEST_PATH.read_bytes() + b" ")
        with self.assertRaises(h.ProfileBackupError):
            h.load_reference_manifest(tampered)
        # 不检查 git 时不得宣称已核对 A 线静态契约
        no_git = h.verify_reference(check_git=False)
        self.assertFalse(no_git["ok"])
        self.assertIn("a_line_git_reference_unverified", no_git["issues"])
        self.assertIn("a_line_contract_anchors_unverified", no_git["issues"])
        self.assertFalse(no_git["a_line_contract_anchors_verified"])
        # 模块源码不硬编码本机绝对路径或导出真实素材
        text = Path(h.__file__).read_text(encoding="utf-8")
        self.assertNotIn(("/" + "Volumes/"), text)
        self.assertNotIn("upload.ultrahardcore.net", text)
        self.assertNotIn("import aetheria_m0", text)

    # 2
    def test_fixture_multi_role_shared_resources_pure_and_runtime_d32_valid(self) -> None:
        pure_ws = self._new_ws()
        rt_ws = self._new_ws()
        pure = self._fixture(pure_ws, runtime=False)
        rt = self._fixture(rt_ws, runtime=True)
        pure_facts = h.inspect_snapshot_database(pure_ws, pure["source_db"])
        rt_facts = h.inspect_snapshot_database(rt_ws, rt["source_db"])
        self.assertEqual(pure_facts["structure_mode"], "pure_sql_baseline")
        self.assertEqual(rt_facts["structure_mode"], "runtime_a94_complete")
        self.assertEqual(set(pure_facts["character_ids"]), {"char-alpha", "char-beta"})
        self.assertEqual(pure_facts["counts"]["character_count"], 2)
        self.assertEqual(pure_facts["counts"]["persona_versions_count"], 5)
        self.assertEqual(
            pure_facts["character_versions"],
            [
                {"character_id": "char-alpha", "profile_version": 2, "persona_versions": [1, 2, 3], "latest_persona_version": 3},
                {"character_id": "char-beta", "profile_version": 3, "persona_versions": [1, 2], "latest_persona_version": 2},
            ],
        )
        self.assertEqual(rt_facts["character_versions"], pure_facts["character_versions"])
        alpha_binding = pure_facts["bindings"][0]
        beta_binding = pure_facts["bindings"][1]
        self.assertEqual((alpha_binding["outfit_generation"], alpha_binding["active_binding_generation"]), (1, 1))
        self.assertEqual((beta_binding["outfit_generation"], beta_binding["active_binding_generation"]), (2, 1))
        for binding in (alpha_binding, beta_binding):
            self.assertRegex(binding["active_selection_id"], r"^[0-9a-f]{32}$")
        self.assertEqual(
            pure_facts["character_versions"][0]["profile_version"],
            2,
        )
        self.assertNotEqual(
            pure_facts["character_versions"][0]["profile_version"],
            pure_facts["character_versions"][0]["latest_persona_version"],
        )
        self.assertNotEqual(
            pure_facts["character_versions"][1]["profile_version"],
            pure_facts["character_versions"][1]["latest_persona_version"],
        )
        self.assertEqual(pure_facts["counts"]["conversation_history_rows"], 8)
        self.assertEqual(pure_facts["counts"]["memory_versions_rows"], 8)
        self.assertEqual(pure_facts["counts"]["memory_tombstone_rows"], 2)
        self.assertEqual(pure_facts["counts"]["relationship_rows"], 2)
        self.assertEqual(pure_facts["watermarks"]["tombstone_max_seq"], 2)
        self.assertEqual(
            pure_facts["watermarks"]["tombstone_by_character"],
            [["char-alpha", 1], ["char-beta", 2]],
        )
        self.assertEqual(pure_facts["watermarks"]["suppressed_source_rows"], 2)
        self.assertEqual(pure_facts["watermarks"]["revoked_perception_grant_rows"], 1)
        self.assertEqual(pure_facts["watermarks"]["revoked_perception_grant_max_version"], 3)
        self.assertEqual(pure_facts["watermarks"]["granted_or_paused_perception_grant_rows"], 1)
        self.assertGreaterEqual(pure_facts["watermarks"]["memory_review_max_seq"], 8)
        self.assertEqual(pure_facts["table_count"], 98)
        for ws, facts in ((pure_ws, pure_facts), (rt_ws, rt_facts)):
            resources = h._scan_source_resources(ws)
            packages = {k: v[0] for k, v in resources["manifests"].items()}
            closure = h._verify_bindings_against_packages(facts["bindings"], packages)
            self.assertEqual(closure["shared"], ["syn-shared-pet@1"])
            self.assertEqual(
                closure["referenced"],
                ["syn-alpha-outfit@1", "syn-beta-outfit@1", "syn-shared-pet@1"],
            )
            self.assertEqual(len(facts["bindings"]), 2)
            self.assertEqual(
                facts["bindings"][0]["model_ref"],
                facts["bindings"][1]["model_ref"],
            )
            for package in packages.values():
                self.assertEqual(set(package["capabilities"]), set(h.SYNTHETIC_CAPABILITY_KEYS))
                self.assertRegex(package["capabilities"]["outfit_id"], h.SAFE_KEY_RE)
                self.assertRegex(package["capabilities"]["mapping_version"], h.SAFE_KEY_RE)
            # D32 审计在 fixture 创建与 inspect 路径均通过
            audit = d32.audit_database_file(ws, pure["source_db"] if ws is pure_ws else rt["source_db"], expected_version=25)
            self.assertTrue(audit["ok"])
            self.assertTrue(audit["business_ok"])
            self.assertFalse(audit["product_activation"])
        # 合成资源文件确为合成替身字节，不含真实图片/私有文件
        for spec in h._synthetic_package_specs():
            for data in spec["data"].values():
                self.assertTrue(b"SYNTHETIC" in data or b"SyntheticStandin" in data)
        self.assertIn(b"SYNTHETIC", (pure_ws.root / "source_resources/files/syn-alpha-outfit/1/outfit/alpha.png").read_bytes())
        self.assertIn(b'"SyntheticStandin"', (pure_ws.root / "source_resources/files/syn-shared-pet/1/model/model.model3.json").read_bytes())
        # 真实票字段格式：uuid4().hex 形态的 core_epoch/lease/selection_id，非整数/非伪类型
        conn = sqlite3.connect(str(pure["source_db"]))
        try:
            row = conn.execute(
                "SELECT generation,active FROM pet_outfits WHERE character_id='char-beta'"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row[0], 2)
        active = json.loads(row[1])
        self.assertEqual(active["ticket"]["binding_generation"], 1)
        ref_manifest = h.load_reference_manifest()
        self.assertEqual(set(active["ticket"]), set(ref_manifest["a_line_static_facts"]["outfit_ticket_fields"]))
        for key in ("core_epoch", "lease", "selection_id"):
            self.assertIs(type(active["ticket"][key]), str)
            self.assertRegex(active["ticket"][key], r"^[0-9a-f]{32}$")
        # 有效历史绑定（pet_outfits.generation=2, active binding_generation=1）可备份与恢复
        hist_backup = h.create_profile_backup(pure_ws, "hist-binding-b")
        self.assertEqual(
            (hist_backup["manifest"]["resources"]["bindings"][1]["outfit_generation"],
             hist_backup["manifest"]["resources"]["bindings"][1]["active_binding_generation"]),
            (2, 1),
        )
        h.verify_profile_archive(pure_ws, "hist-binding-b")
        hist_restored = h.restore_profile_archive(pure_ws, "hist-binding-b", "hist-restored")
        self.assertEqual(
            (hist_restored["database"]["bindings"][1]["outfit_generation"],
             hist_restored["database"]["bindings"][1]["active_binding_generation"]),
            (2, 1),
        )
        conn = d32.open_controlled_connection(pure_ws, hist_restored["restored_db"])
        try:
            row2 = conn.execute(
                "SELECT generation,active FROM pet_outfits WHERE character_id='char-beta'"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row2[0], 2)
        self.assertEqual(json.loads(row2[1])["ticket"]["binding_generation"], 1)
        # 校验器直接拒绝未来/零/布尔/浮点/字符串 binding_generation 与伪票字段
        valid_binding = dict(beta_binding)
        for bad_gen in (3, 0, -1, True, 1.0, "1", None):
            bad = dict(valid_binding)
            bad["active_binding_generation"] = bad_gen
            with self.assertRaises(h.BindingConflictError):
                h._validate_binding_object(bad)
        bad = dict(valid_binding)
        bad["outfit_generation"] = True
        with self.assertRaises(h.BindingConflictError):
            h._validate_binding_object(bad)
        # DB 中伪票/未来代际/错 binding 字段在备份预检时拒绝且不发布归档
        mutations = [
            ("core_epoch_int", lambda ticket, active: ticket.__setitem__("core_epoch", 1)),
            ("lease_short", lambda ticket, active: ticket.__setitem__("lease", "lease-1")),
            ("selection_upper", lambda ticket, active: ticket.__setitem__("selection_id", ticket["selection_id"].upper())),
            ("binding_zero", lambda ticket, active: ticket.__setitem__("binding_generation", 0)),
            ("binding_future", lambda ticket, active: ticket.__setitem__("binding_generation", 3)),
            ("binding_bool", lambda ticket, active: ticket.__setitem__("binding_generation", True)),
            ("binding_str", lambda ticket, active: ticket.__setitem__("binding_generation", "1")),
            ("mapping_wrong", lambda ticket, active: ticket.__setitem__("mapping_version", "wrong-mapping-1")),
            ("outfit_wrong", lambda ticket, active: ticket.__setitem__("outfit_id", "wrong-outfit")),
        ]
        for label, mutate in mutations:
            bad_ws = self._new_ws()
            info = self._fixture(bad_ws, runtime=False)
            c = sqlite3.connect(str(info["source_db"]))
            try:
                row = c.execute(
                    "SELECT active FROM pet_outfits WHERE character_id='char-beta'"
                ).fetchone()
                active_obj = json.loads(row[0])
                mutate(active_obj["ticket"], active_obj)
                c.execute(
                    "UPDATE pet_outfits SET active=? WHERE character_id='char-beta'",
                    (json.dumps(active_obj, separators=(",", ":"), sort_keys=True),),
                )
                c.commit()
            finally:
                c.close()
            with self.assertRaises(h.BindingConflictError, msg=label):
                h.create_profile_backup(bad_ws, "bad-ticket")
            self.assertFalse((bad_ws.root / "archives/bad-ticket").exists())

    # 3
    def test_archive_manifest_strict_types_hashes_and_scope_weights(self) -> None:
        backup = self._backup(name="strict-b")
        manifest = backup["manifest"]
        h.validate_archive_manifest(manifest)
        self.assertEqual(manifest["format"], h.ARCHIVE_FORMAT)
        self.assertEqual(manifest["format_version"], 1)
        self.assertEqual(manifest["schema_version"], 25)
        self.assertRegex(manifest["archive_id"], r"^[0-9a-f]{32}$")
        self.assertTrue(h._valid_utc_timestamp(manifest["exported_at"]))
        self.assertTrue(manifest["synthetic_only"])
        self.assertEqual(manifest["scope"]["kind"], "full_personal_profile")
        self.assertEqual(manifest["scope"]["owner_ids"], sorted(manifest["scope"]["owner_ids"]))
        self.assertEqual(manifest["scope"]["character_ids"], ["char-alpha", "char-beta"])
        self.assertEqual(manifest["scope"]["data_categories"], list(h.DATA_CATEGORIES))
        self.assertEqual(manifest["scope"]["excluded_categories"], list(h.EXCLUDED_CATEGORIES))
        self.assertEqual(manifest["a_line_reference"]["a_line_commit"], h.A_LINE_COMMIT)
        self.assertEqual(manifest["a_line_reference"]["a94_schema_commit"], h.A94_SCHEMA_COMMIT)
        self.assertEqual(manifest["a_line_reference"]["store_version"], 25)
        self.assertEqual(manifest["version_info"], h.VERSION_INFO)
        self.assertEqual(
            manifest["version_info"]["application_version"],
            {"status": "not_applicable_synthetic_workspace", "value": None},
        )
        self.assertEqual(
            manifest["version_info"]["core_version"],
            {"status": "not_applicable_synthetic_workspace", "value": None},
        )
        self.assertEqual(
            manifest["version_info"]["api_version"],
            {"status": "not_applicable_synthetic_workspace", "value": None},
        )
        self.assertEqual(
            manifest["version_info"]["dsh_version"],
            {"status": "not_applicable_synthetic_workspace", "value": None},
        )
        self.assertIs(manifest["version_info"]["version_probe_performed"], False)
        self.assertEqual(
            manifest["character_versions"],
            [
                {"character_id": "char-alpha", "profile_version": 2, "persona_versions": [1, 2, 3], "latest_persona_version": 3},
                {"character_id": "char-beta", "profile_version": 3, "persona_versions": [1, 2], "latest_persona_version": 2},
            ],
        )
        self.assertNotEqual(
            manifest["character_versions"][0]["profile_version"],
            manifest["character_versions"][0]["latest_persona_version"],
        )
        self.assertEqual(
            (manifest["resources"]["bindings"][1]["outfit_generation"],
             manifest["resources"]["bindings"][1]["active_binding_generation"]),
            (2, 1),
        )
        self.assertEqual(manifest["database"]["schema_version"], 25)
        self.assertEqual(manifest["database"]["structure_mode"], "pure_sql_baseline")
        self.assertEqual(manifest["database"]["table_count"], 98)
        self.assertEqual(len(manifest["database"]["tables"]), 98)
        self.assertTrue(manifest["database"]["wal_consistent_snapshot"])
        self.assertTrue(manifest["database"]["journal_mode_normalized"])
        self.assertEqual(manifest["resources"]["package_count"], 3)
        self.assertEqual(manifest["resources"]["file_count"], 4)
        self.assertEqual(manifest["resources"]["total_bytes"], 196)
        self.assertEqual(manifest["resources"]["shared_package_refs"], ["syn-shared-pet@1"])
        self.assertEqual(manifest["missing_dependencies"], [])
        self.assertEqual(manifest["watermarks"]["tombstone_max_seq"], 2)
        self.assertEqual(manifest["watermarks"]["revoked_perception_grant_max_version"], 3)
        archive = self.ws.root / "archives" / "strict-b"
        manifest_bytes = (archive / "manifest.json").read_bytes()
        self.assertEqual(
            (archive / "manifest.sha256").read_bytes(),
            (h._sha256_bytes(manifest_bytes) + "\n").encode("ascii"),
        )
        # 严格清单校验：布尔/浮点/额外字段/坏类型/缺字段/坏哈希/非空 missing_dependencies
        def bad(mutator, exc=h.ProfileBackupError):
            obj = copy.deepcopy(manifest)
            mutator(obj)
            with self.assertRaises(exc):
                h.validate_archive_manifest(obj)

        bad(lambda o: o["database"].__setitem__("schema_version", True))
        bad(lambda o: o["resources"].__setitem__("total_bytes", 196.0))
        bad(lambda o: o.__setitem__("extra", 1))
        bad(lambda o: o["scope"].__setitem__("character_ids", ["char-beta", "char-alpha"]))
        bad(lambda o: o["scope"].__setitem__("character_ids", ["char-alpha", "char-alpha"]))
        bad(lambda o: o["scope"].__setitem__("excluded_categories", ["credentials"]))
        bad(lambda o: o["database"].__setitem__("sha256", "0" * 63))
        bad(lambda o: o["database"].__setitem__("tables", o["database"]["tables"][:-1]))
        bad(lambda o: o["resources"]["packages"][0].__setitem__("schema", True))
        bad(lambda o: o["resources"]["packages"][0].__setitem__("size", True))
        bad(lambda o: o["resources"]["packages"][0].__setitem__("dependencies", ["x@1"]))
        bad(lambda o: o["resources"]["packages"][0]["files"].__setitem__("../x.png", {"size": 1, "sha256": "0" * 64}))
        bad(lambda o: o.__setitem__("missing_dependencies", "missing"))
        bad(lambda o: o.pop("watermarks"))
        bad(lambda o: o["database"].__setitem__("structure_mode", "unknown"))
        bad(lambda o: o["scope"].__setitem__("kind", "single_role"))
        # 版本信息必须如实标记缺失/不适用，禁止编造版本或伪装已探测
        bad(lambda o: o["version_info"].__setitem__("application_version", {"status": "installed", "value": "1.0"}))
        bad(lambda o: o["version_info"]["core_version"].__setitem__("value", "core-1.0"))
        bad(lambda o: o["version_info"]["api_version"].__setitem__("status", "available"))
        # 即使 status/value 相同类型错误也必须拒绝（bool 冒充 int 等）
        bad(lambda o: o["version_info"].__setitem__("application_version", {"status": "x", "value": 1}))
        bad(lambda o: o["version_info"].__setitem__("version_probe_performed", True))
        bad(lambda o: o["version_info"].__setitem__("version_probe_performed", 0))
        bad(lambda o: o["version_info"].pop("dsh_version"))
        bad(lambda o: o.__setitem__("version_info", "1.0"))
        # 人格版本与资料版本分列、可复核且不得混同/缺字段/布尔浮点冒充
        bad(lambda o: o["character_versions"][0].__setitem__("profile_version", True))
        bad(lambda o: o["character_versions"][0].__setitem__("profile_version", 2.0))
        bad(lambda o: o["character_versions"][0].__setitem__("persona_versions", [1, 3]))
        bad(lambda o: o["character_versions"][0].__setitem__("persona_versions", [1, 2, 2]))
        bad(lambda o: o["character_versions"][0].__setitem__("persona_versions", [True, 2, 3]))
        bad(lambda o: o["character_versions"][0].__setitem__("latest_persona_version", 2))
        bad(lambda o: o["character_versions"][0].pop("persona_versions"))
        bad(lambda o: o["character_versions"].pop())
        bad(lambda o: o["character_versions"].reverse())
        # 绑定代际/票字段严格类型与历史代际规则
        bad(lambda o: o["resources"]["bindings"][1].__setitem__("active_binding_generation", True))
        bad(lambda o: o["resources"]["bindings"][1].__setitem__("active_binding_generation", 1.0))
        bad(lambda o: o["resources"]["bindings"][1].__setitem__("active_binding_generation", 0))
        bad(lambda o: o["resources"]["bindings"][1].__setitem__("active_binding_generation", 3))
        bad(lambda o: o["resources"]["bindings"][1].__setitem__("active_binding_generation", None))
        bad(lambda o: o["resources"]["bindings"][0].__setitem__("outfit_generation", True))
        bad(lambda o: o["resources"]["bindings"][0].__setitem__("active_selection_id", "not-a-uuid"))
        bad(lambda o: o["resources"]["bindings"][0].__setitem__("active_selection_id", "A" * 32))
        bad(lambda o: o["resources"]["bindings"][0].__setitem__("active_mapping_version", ""))
        # 合成资源 capability 组合必须严格可核对
        bad(lambda o: o["resources"]["packages"][0]["capabilities"].pop("outfit_id"))
        bad(lambda o: o["resources"]["packages"][0]["capabilities"].__setitem__("extra", "x"))
        bad(lambda o: o["resources"]["packages"][0]["capabilities"].__setitem__("mapping_version", ""))
        bad(lambda o: o["resources"]["packages"][0].__setitem__("capabilities", {"synthetic_fixture": "x"}))
        # 包清单资源契约：敏感文件/坏扩展名/超大/重复大小写路径
        pkg = copy.deepcopy(manifest["resources"]["packages"][0])
        pkg["files"]["model/credentials.json"] = {"size": 1, "sha256": "0" * 64}
        pkg["size"] += 1
        with self.assertRaises(h.ResourceError):
            h.validate_package_manifest(pkg)
        pkg2 = copy.deepcopy(manifest["resources"]["packages"][0])
        pkg2["files"]["model/evil.exe"] = {"size": 1, "sha256": "0" * 64}
        pkg2["size"] += 1
        with self.assertRaises(h.ResourceError):
            h.validate_package_manifest(pkg2)
        pkg3 = copy.deepcopy(manifest["resources"]["packages"][0])
        rel3 = next(iter(pkg3["files"]))
        pkg3["files"][rel3.upper()] = pkg3["files"][rel3]
        with self.assertRaises(h.ResourceError):
            h.validate_package_manifest(pkg3)
        pkg4 = copy.deepcopy(manifest["resources"]["packages"][0])
        pkg4["capabilities"]["outfit_id"] = "wrong"
        self.assertNotEqual(pkg4["capabilities"]["outfit_id"], manifest["resources"]["packages"][0]["capabilities"]["outfit_id"])
        # 包清单本身校验通过；与绑定错配由闭包校验拒绝
        h.validate_package_manifest(pkg4)
        bindings_copy = copy.deepcopy(manifest["resources"]["bindings"])
        packages_copy = {
            (p["package_id"], p["package_version"]): copy.deepcopy(p)
            for p in manifest["resources"]["packages"]
        }
        packages_copy[(pkg4["package_id"], pkg4["package_version"])] = pkg4
        with self.assertRaises(h.BindingConflictError):
            h._verify_bindings_against_packages(bindings_copy, packages_copy)

    # 4
    def test_wal_consistent_snapshot_committed_only_and_signature_stable(self) -> None:
        fixture = self._fixture()
        source = fixture["source_db"]
        wal = h.begin_wal_capture_transaction(
            source,
            committed_description="合成已提交-WAL-唯一标记",
            uncommitted_description="合成未提交-事务-唯一禁止标记",
        )
        try:
            self.assertTrue(os.path.exists(str(source) + "-wal"))
            self.assertTrue(os.path.exists(str(source) + "-shm"))
            sig_before = h._source_db_signature(self.ws, source)
            backup = h.create_profile_backup(self.ws, "wal-b")
            sig_after = h._source_db_signature(self.ws, source)
        finally:
            wal.rollback()
            wal.close()
        self.assertTrue(h._same_source_signature(sig_before, sig_after))
        self.assertTrue(backup["manifest"]["database"]["wal_consistent_snapshot"])
        self.assertTrue(backup["manifest"]["database"]["journal_mode_normalized"])
        self.assertEqual(backup["manifest"]["version_info"], h.VERSION_INFO)
        self.assertEqual(backup["manifest"]["character_versions"][0]["persona_versions"], [1, 2, 3])
        self.assertEqual(backup["manifest"]["character_versions"][1]["profile_version"], 3)
        # 归档快照数据库不含 WAL sidecar 且恢复内容仅含已提交值
        fresh = self._new_ws()
        h.copy_profile_archive(self.ws, "wal-b", fresh, "wal-copy")
        self.assertTrue(h.make_source_fixture_unavailable(self.ws)["source_db_absent"])
        restored = h.restore_profile_archive(fresh, "wal-copy", "wal-restore")
        conn = d32.open_controlled_connection(fresh, restored["restored_db"])
        try:
            desc = conn.execute(
                "SELECT description FROM character_profiles WHERE character_id='char-beta'"
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(desc, "合成已提交-WAL-唯一标记")
        self.assertNotEqual(desc, "合成未提交-事务-唯一禁止标记")
        # 归档目录不含任何 -wal/-shm/-journal 旁文件
        entries = []
        for cur, dirs, files in os.walk(fresh.root / "archives" / "wal-copy"):
            entries.extend(files)
        self.assertFalse(any(n.endswith(("-wal", "-shm", "-journal")) for n in entries))

    # 5
    def test_fresh_isolated_restore_source_unavailable_tables_columns_bytes_d32(self) -> None:
        fixture = self._fixture()
        source_sig = h._source_db_signature(self.ws, fixture["source_db"])
        backup = self._backup(name="iso-b")
        manifest = backup["manifest"]
        fresh = self._new_ws()
        h.copy_profile_archive(self.ws, "iso-b", fresh, "iso-copy")
        unavail = h.make_source_fixture_unavailable(self.ws)
        self.assertTrue(unavail["source_db_absent"])
        self.assertTrue(unavail["source_resources_absent"])
        self.assertFalse((self.ws.root / "source_resources").exists())
        restored = h.restore_profile_archive(fresh, "iso-copy", "iso-restore")
        db_facts = restored["database"]
        self.assertEqual(db_facts["sha256"], manifest["database"]["sha256"])
        self.assertEqual(db_facts["tables"], manifest["database"]["tables"])
        self.assertEqual(db_facts["row_digest"], manifest["database"]["row_digest"])
        self.assertEqual(db_facts["schema_fingerprint"], manifest["database"]["schema_fingerprint"])
        self.assertEqual(db_facts["table_count"], 98)
        self.assertEqual(db_facts["structure_mode"], "pure_sql_baseline")
        self.assertEqual(db_facts["watermarks"], manifest["watermarks"])
        self.assertEqual(db_facts["bindings"], manifest["resources"]["bindings"])
        self.assertEqual(db_facts["character_versions"], manifest["character_versions"])
        # 逐表逐列：实际恢复库的每张表列名/行摘要与清单逐项一致
        conn = d32.open_controlled_connection(fresh, restored["restored_db"])
        try:
            for entry in manifest["database"]["tables"]:
                qname = entry["name"].replace('"', '""')
                cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{qname}")').fetchall()]
                self.assertEqual(cols, entry["columns"])
                rows = conn.execute(f'SELECT * FROM "{qname}"').fetchall()
                self.assertEqual(len(rows), entry["row_count"])
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 25)
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            conn.close()
        audit = d32.audit_database_file(fresh, restored["restored_db"], expected_version=25)
        self.assertTrue(audit["ok"])
        self.assertTrue(audit["business_ok"])
        self.assertFalse(audit["product_activation"])
        # 资源根布局与字节逐文件核对
        scan = h._scan_resources_root(restored["restored_resources"])
        packages = {k: v[0] for k, v in scan["manifests"].items()}
        self.assertEqual(
            packages,
            {(p["package_id"], p["package_version"]): p for p in manifest["resources"]["packages"]},
        )
        for (pid, ver), pkg in packages.items():
            for rel, meta in pkg["files"].items():
                data = (restored["restored_resources"] / "files" / pid / ver / rel).read_bytes()
                self.assertEqual(len(data), meta["size"])
                self.assertEqual(h._sha256_bytes(data), meta["sha256"])
        closure = h._verify_bindings_against_packages(db_facts["bindings"], packages)
        self.assertEqual(closure["shared"], ["syn-shared-pet@1"])
        # 预览缺省隔离且严禁离线激活/历史授权不生效
        preview = restored["preview"]
        self.assertTrue(preview["quarantined"])
        self.assertTrue(preview["requires_watermark_merge"])
        self.assertFalse(preview["restorable"])
        self.assertFalse(preview["scope_watermark_merged"])
        self.assertFalse(preview["scope_watermark_merge_verified"])
        self.assertFalse(preview["per_character_watermark_verified"])
        self.assertFalse(preview["authority_verified"])
        self.assertTrue(preview["version_info_marked_not_applicable"])
        self.assertFalse(preview["version_probe_performed"])
        self.assertTrue(preview["character_version_records_verified"])
        self.assertFalse(preview["activation_allowed"])
        self.assertFalse(preview["offline_activation"])
        self.assertFalse(preview["historical_grants_activated"])
        self.assertEqual(preview["effective_authorization_after_restore"], 0)
        self.assertTrue(preview["requires_permission_reauthorization"])
        self.assertTrue(preview["requires_pairing_reestablishment"])
        self.assertFalse(preview["deleted_or_revoked_resurrected"])
        self.assertEqual(preview["missing_resource_count"], 0)
        self.assertEqual(preview["binding_conflict_count"], 0)
        self.assertEqual(restored["status"], "quarantined")
        self.assertFalse(restored["offline_activation"])
        self.assertFalse(restored["product_activation"])
        self.assertFalse(restored["in_place_upgrade"])
        self.assertFalse(restored["authority_verified"])
        self.assertFalse(restored["scope_watermark_merged"])
        self.assertFalse(restored["scope_watermark_merge_verified"])
        self.assertFalse(restored["per_character_watermark_verified"])
        self.assertEqual(db_facts["bindings"][1]["outfit_generation"], 2)
        self.assertEqual(db_facts["bindings"][1]["active_binding_generation"], 1)
        self.assertEqual(db_facts["character_versions"][0]["latest_persona_version"], 3)
        self.assertEqual(db_facts["character_versions"][0]["profile_version"], 2)
        self.assertEqual(db_facts["character_versions"][1]["latest_persona_version"], 2)
        self.assertEqual(db_facts["character_versions"][1]["profile_version"], 3)
        # 恢复后墓碑/撤权历史保留，不复活
        conn = d32.open_controlled_connection(fresh, restored["restored_db"])
        try:
            self.assertEqual(conn.execute("SELECT count(*),max(seq) FROM memory_tombstones").fetchone(), (2, 2))
            self.assertEqual(conn.execute("SELECT count(*) FROM memory_suppressed_sources").fetchone()[0], 2)
            self.assertEqual(
                conn.execute("SELECT count(*),max(version) FROM perception_grants WHERE status='revoked'").fetchone(),
                (1, 3),
            )
            self.assertEqual(
                conn.execute("SELECT status FROM perception_grants WHERE permission_id='perm-hist-granted'").fetchone()[0],
                "granted",
            )
        finally:
            conn.close()
        # 源被本测试消耗；原始源不因恢复操作被访问（源工作区已不可用）
        self.assertFalse(os.path.exists(fixture["source_db"]))
        self.assertNotEqual(source_sig["db_sha"], "")

    # 6
    def test_runtime_index_archive_restore_preserves_indexes_and_closure(self) -> None:
        fixture = self._fixture(runtime=True)
        backup = self._backup(name="rt-b", runtime=True)
        manifest = backup["manifest"]
        self.assertEqual(manifest["database"]["structure_mode"], "runtime_a94_complete")
        verified = h.verify_profile_archive(self.ws, "rt-b")
        self.assertEqual(verified["database"]["structure_mode"], "runtime_a94_complete")
        fresh = self._new_ws()
        h.copy_profile_archive(self.ws, "rt-b", fresh, "rt-copy")
        h.make_source_fixture_unavailable(self.ws)
        restored = h.restore_profile_archive(fresh, "rt-copy", "rt-restore")
        self.assertEqual(restored["database"]["structure_mode"], "runtime_a94_complete")
        self.assertEqual(restored["database"]["tables"], manifest["database"]["tables"])
        self.assertEqual(restored["database"]["schema_fingerprint"], manifest["database"]["schema_fingerprint"])
        self.assertEqual(restored["database"]["character_versions"], manifest["character_versions"])
        self.assertEqual(manifest["version_info"], h.VERSION_INFO)
        self.assertEqual(manifest["resources"]["bindings"][1]["outfit_generation"], 2)
        self.assertEqual(manifest["resources"]["bindings"][1]["active_binding_generation"], 1)
        audit = d32.audit_database_file(fresh, restored["restored_db"], expected_version=25)
        self.assertEqual(audit["classification"], "runtime_a94_complete")
        self.assertTrue(audit["ok"])
        self.assertTrue(audit["business_ok"])
        conn = d32.open_controlled_connection(fresh, restored["restored_db"])
        try:
            defs = {
                r[0]: r[1]
                for r in conn.execute(
                    "SELECT name,sql FROM sqlite_schema WHERE type='index' "
                    "AND name IN ('history_search_role','history_search_chat')"
                ).fetchall()
            }
        finally:
            conn.close()
        self.assertEqual(set(defs), {"history_search_role", "history_search_chat"})
        for name, sql in defs.items():
            self.assertIn("ON experience_sources", sql)
            self.assertIn("message_id IS NOT NULL", sql)
        self.assertEqual(restored["preview"]["resource_package_count"], 3)
        self.assertEqual(restored["preview"]["resource_file_count"], 4)
        self.assertTrue(restored["preview"]["quarantined"])
        self.assertTrue(restored["preview"]["requires_watermark_merge"])
        self.assertFalse(restored["preview"]["restorable"])
        self.assertFalse(restored["preview"]["authority_verified"])
        self.assertFalse(restored["preview"]["scope_watermark_merge_verified"])
        self.assertTrue(restored["preview"]["character_version_records_verified"])
        self.assertFalse(restored["preview"]["activation_allowed"])

    # 7
    def test_preview_quarantine_watermark_relations_and_no_activation(self) -> None:
        self._fixture()
        self._backup(name="wm-b")
        archive_manifest_sha = cd.sha256_file(self.ws.root / "archives/wm-b/manifest.json")
        cases = (
            ("missing", None, "missing", False, 0, 0, 0, "missing", "missing",
             ["missing_trusted_latest_watermark", "scope_watermark_merge_unverified"]),
            ("older", {"tombstone_max_seq": 0, "revoked_perception_grant_max_version": 0},
             "trusted_older", False, 0, 2, 0, "older", "older",
             ["older_trusted_tombstone_watermark", "older_trusted_revocation_watermark",
              "scope_watermark_merge_unverified"]),
            ("mixed", {"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 1},
             "trusted_mixed", False, 1, 1, 1, "newer", "older",
             ["newer_trusted_tombstone_watermark", "older_trusted_revocation_watermark",
              "mixed_trusted_watermark_directions", "scope_watermark_merge_unverified"]),
            ("equal", {"tombstone_max_seq": 2, "revoked_perception_grant_max_version": 3},
             "digest_equal", True, 0, 0, 0, "equal", "equal",
             ["global_watermark_digest_equal_scope_merge_unverified",
              "scope_watermark_merge_unverified"]),
            ("newer_tomb", {"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 3},
             "trusted_newer", False, 1, 0, 0, "newer", "equal",
             ["newer_trusted_tombstone_watermark", "scope_watermark_merge_unverified"]),
            ("newer_rev", {"tombstone_max_seq": 2, "revoked_perception_grant_max_version": 4},
             "trusted_newer", False, 1, 0, 0, "equal", "newer",
             ["newer_trusted_revocation_watermark", "scope_watermark_merge_unverified"]),
            ("newer_both", {"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 4},
             "trusted_newer", False, 2, 0, 0, "newer", "newer",
             ["newer_trusted_tombstone_watermark", "newer_trusted_revocation_watermark",
              "scope_watermark_merge_unverified"]),
        )
        for tag, tw, rel, digest_eq, newc, oldc, mixc, tcomp, rcomp, reasons in cases:
            p = h.preview_profile_archive(self.ws, "wm-b", trusted_watermarks=tw)
            self.assertTrue(p["quarantined"], tag)
            self.assertTrue(p["requires_watermark_merge"], tag)
            self.assertEqual(p["status"], "quarantined", tag)
            self.assertEqual(p["trusted_watermark_supplied"], tw is not None, tag)
            self.assertEqual(p["trusted_watermark_relation"], rel, tag)
            self.assertIs(p["trusted_watermark_digest_equal"], digest_eq, tag)
            self.assertEqual(p["watermark_tombstone_comparison"], tcomp, tag)
            self.assertEqual(p["watermark_revocation_comparison"], rcomp, tag)
            self.assertEqual(p["newer_watermark_conflict_count"], newc, tag)
            self.assertEqual(p["older_watermark_conflict_count"], oldc, tag)
            self.assertEqual(p["mixed_watermark_conflict_count"], mixc, tag)
            self.assertFalse(p["scope_watermark_merged"], tag)
            self.assertFalse(p["scope_watermark_merge_verified"], tag)
            self.assertFalse(p["per_character_watermark_verified"], tag)
            self.assertTrue(p["scope_watermark_verification_pending"], tag)
            self.assertTrue(p["authority_verification_pending"], tag)
            self.assertFalse(p["restorable"], tag)
            self.assertTrue(p["restore_integrity_verified"], tag)
            self.assertFalse(p["activation_allowed"], tag)
            self.assertFalse(p["offline_activation"], tag)
            self.assertFalse(p["historical_grants_activated"], tag)
            self.assertEqual(p["effective_authorization_after_restore"], 0, tag)
            self.assertFalse(p["authority_verified"], tag)
            self.assertEqual(p["quarantine_reasons"], reasons, tag)
            self.assertEqual(p["missing_resource_count"], 0, tag)
            self.assertEqual(p["binding_conflict_count"], 0, tag)
            self.assertTrue(p["version_info_marked_not_applicable"], tag)
            self.assertFalse(p["version_probe_performed"], tag)
            self.assertTrue(p["character_version_records_verified"], tag)
            self.assertTrue(p["synthetic_route_mapping_only"], tag)
            self.assertFalse(p["historical_lease_reactivated"], tag)
            self.assertFalse(p["outfit_activation_performed"], tag)
            self.assertEqual(p["watermark_tombstone_max_seq"], 2, tag)
            self.assertEqual(p["watermark_revoked_grant_max_version"], 3, tag)
        # 实际恢复：缺失/更旧/混合/相等/更新五种输入全部保持隔离、待合并、不激活
        restore_cases = (
            ("wm-r-missing", None, "missing", False, 0, 0, 0),
            ("wm-r-older", {"tombstone_max_seq": 0, "revoked_perception_grant_max_version": 0},
             "trusted_older", False, 0, 2, 0),
            ("wm-r-mixed", {"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 1},
             "trusted_mixed", False, 1, 1, 1),
            ("wm-r-equal", {"tombstone_max_seq": 2, "revoked_perception_grant_max_version": 3},
             "digest_equal", True, 0, 0, 0),
            ("wm-r-newer", {"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 4},
             "trusted_newer", False, 2, 0, 0),
        )
        for restore_name, tw, rel, digest_eq, newc, oldc, mixc in restore_cases:
            r = h.restore_profile_archive(
                self.ws, "wm-b", restore_name, trusted_watermarks=tw
            )
            self.assertEqual(r["status"], "quarantined", restore_name)
            self.assertTrue(r["quarantined"], restore_name)
            self.assertTrue(r["requires_watermark_merge"], restore_name)
            self.assertEqual(r["trusted_watermark_relation"], rel, restore_name)
            self.assertIs(r["trusted_watermark_digest_equal"], digest_eq, restore_name)
            self.assertFalse(r["scope_watermark_merged"], restore_name)
            self.assertFalse(r["scope_watermark_merge_verified"], restore_name)
            self.assertFalse(r["per_character_watermark_verified"], restore_name)
            self.assertTrue(r["scope_watermark_verification_pending"], restore_name)
            self.assertTrue(r["authority_verification_pending"], restore_name)
            self.assertFalse(r["authority_verified"], restore_name)
            self.assertFalse(r["activation_allowed"], restore_name)
            self.assertFalse(r["offline_activation"], restore_name)
            self.assertFalse(r["product_activation"], restore_name)
            self.assertFalse(r["in_place_upgrade"], restore_name)
            p = r["preview"]
            self.assertTrue(p["quarantined"], restore_name)
            self.assertTrue(p["requires_watermark_merge"], restore_name)
            self.assertEqual(p["status"], "quarantined", restore_name)
            self.assertEqual(p["trusted_watermark_relation"], rel, restore_name)
            self.assertIs(p["trusted_watermark_digest_equal"], digest_eq, restore_name)
            self.assertEqual(p["newer_watermark_conflict_count"], newc, restore_name)
            self.assertEqual(p["older_watermark_conflict_count"], oldc, restore_name)
            self.assertEqual(p["mixed_watermark_conflict_count"], mixc, restore_name)
            self.assertFalse(p["restorable"], restore_name)
            self.assertTrue(p["restore_integrity_verified"], restore_name)
            self.assertTrue(p["synthetic_route_mapping_only"], restore_name)
            self.assertFalse(p["historical_lease_reactivated"], restore_name)
            self.assertFalse(p["outfit_activation_performed"], restore_name)
            self.assertFalse(r["historical_lease_reactivated"], restore_name)
            self.assertFalse(r["outfit_activation_performed"], restore_name)
            self.assertFalse(p["scope_watermark_merged"], restore_name)
            self.assertFalse(p["scope_watermark_merge_verified"], restore_name)
            self.assertFalse(p["per_character_watermark_verified"], restore_name)
            self.assertTrue(p["scope_watermark_verification_pending"], restore_name)
            self.assertTrue(p["authority_verification_pending"], restore_name)
            self.assertFalse(p["authority_verified"], restore_name)
            self.assertFalse(p["activation_allowed"], restore_name)
            self.assertFalse(p["offline_activation"], restore_name)
            self.assertFalse(p["historical_grants_activated"], restore_name)
            self.assertEqual(p["effective_authorization_after_restore"], 0, restore_name)
            self.assertFalse(p["deleted_or_revoked_resurrected"], restore_name)
            self.assertFalse(p["credentials_included"], restore_name)
            self.assertTrue(p["credentials_excluded"], restore_name)
            self.assertEqual(p["watermark_tombstone_max_seq"], 2, restore_name)
            self.assertEqual(p["watermark_revoked_grant_max_version"], 3, restore_name)
            self.assertIn("scope_watermark_merge_unverified", p["quarantine_reasons"], restore_name)
            if rel == "digest_equal":
                self.assertIn(
                    "global_watermark_digest_equal_scope_merge_unverified",
                    p["quarantine_reasons"],
                )
            self.assertEqual(
                r["database"]["character_versions"],
                [
                    {"character_id": "char-alpha", "profile_version": 2, "persona_versions": [1, 2, 3], "latest_persona_version": 3},
                    {"character_id": "char-beta", "profile_version": 3, "persona_versions": [1, 2], "latest_persona_version": 2},
                ],
                restore_name,
            )
            conn = d32.open_controlled_connection(self.ws, r["restored_db"])
            try:
                self.assertEqual(
                    conn.execute("SELECT count(*),max(seq) FROM memory_tombstones").fetchone(),
                    (2, 2),
                    restore_name,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT count(*),max(version) FROM perception_grants WHERE status='revoked'"
                    ).fetchone(),
                    (1, 3),
                    restore_name,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT status FROM perception_grants WHERE permission_id='perm-hist-granted'"
                    ).fetchone()[0],
                    "granted",
                    restore_name,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT status FROM perception_grants WHERE permission_id='perm-hist-revoked'"
                    ).fetchone()[0],
                    "revoked",
                    restore_name,
                )
                active_beta = json.loads(
                    conn.execute(
                        "SELECT active FROM pet_outfits WHERE character_id='char-beta'"
                    ).fetchone()[0]
                )
                self.assertEqual(active_beta["ticket"]["binding_generation"], 1)
                self.assertEqual(
                    conn.execute(
                        "SELECT generation FROM pet_outfits WHERE character_id='char-beta'"
                    ).fetchone()[0],
                    2,
                )
            finally:
                conn.close()
        self.assertEqual(
            cd.sha256_file(self.ws.root / "archives/wm-b/manifest.json"),
            archive_manifest_sha,
        )
        # 非法 trusted_watermarks 拒绝且不产生目标
        invalid_inputs = (
            {"tombstone_max_seq": True, "revoked_perception_grant_max_version": 3},
            {"tombstone_max_seq": 2, "revoked_perception_grant_max_version": 3.0},
            {"tombstone_max_seq": -1, "revoked_perception_grant_max_version": 3},
            {"tombstone_max_seq": 2, "revoked_perception_grant_max_version": 3, "extra": 0},
            {"tombstone_max_seq": 2},
            "bad",
        )
        for idx, bad_tw in enumerate(invalid_inputs):
            name = f"wm-bad-trusted-{idx}"
            with self.assertRaises(h.RestoreError):
                h.restore_profile_archive(
                    self.ws, "wm-b", name, trusted_watermarks=bad_tw
                )
            self.assertFalse((self.ws.db_root / f"{name}.sqlite3").exists())
            self.assertFalse((self.ws.root / "restored_resources" / name).exists())
        with self.assertRaises(h.RestoreError):
            h.preview_profile_archive(
                self.ws, "wm-b",
                trusted_watermarks={"tombstone_max_seq": -1, "revoked_perception_grant_max_version": 3},
            )

    # 8
    def test_missing_extra_corrupt_mixed_binding_manifest_rejections(self) -> None:
        self._fixture()
        self._backup(name="neg-base")
        # 缺漏资源
        v = self._clone(self.ws, "neg-base", "neg-missing")
        os.unlink(v / "resources/packages/syn-shared-pet/1/textures/shared.png")
        with self.assertRaises(h.ArchiveVerificationError):
            h.verify_profile_archive(self.ws, "neg-missing")
        p = h.preview_profile_archive(self.ws, "neg-missing")
        self.assertEqual(p["missing_resource_count"], 1)
        self.assertFalse(p["restorable"])
        self.assertTrue(p["quarantined"])
        self._assert_restore_rejected_clean(self.ws, "neg-missing", "neg-r1")
        # 多余文件
        v = self._clone(self.ws, "neg-base", "neg-extra")
        (v / "resources/packages/syn-shared-pet/1/extra.png").write_bytes(b"extra")
        with self.assertRaises(h.ArchiveVerificationError):
            h.verify_profile_archive(self.ws, "neg-extra")
        p = h.preview_profile_archive(self.ws, "neg-extra")
        self.assertEqual(p["extra_resource_file_count"], 1)
        self._assert_restore_rejected_clean(self.ws, "neg-extra", "neg-r2")
        # 损坏资源
        v = self._clone(self.ws, "neg-base", "neg-corrupt-res")
        target = v / "resources/packages/syn-alpha-outfit/1/outfit/alpha.png"
        target.write_bytes(b"corrupted")
        with self.assertRaises(h.ArchiveVerificationError):
            h.verify_profile_archive(self.ws, "neg-corrupt-res")
        p = h.preview_profile_archive(self.ws, "neg-corrupt-res")
        self.assertGreaterEqual(p["corrupt_resource_count"], 1)
        self._assert_restore_rejected_clean(self.ws, "neg-corrupt-res", "neg-r3")
        # 损坏 DB
        v = self._clone(self.ws, "neg-base", "neg-corrupt-db")
        (v / "database/profile.sqlite3").write_bytes(b"not-a-sqlite-database")
        with self.assertRaises(h.ArchiveVerificationError):
            h.verify_profile_archive(self.ws, "neg-corrupt-db")
        p = h.preview_profile_archive(self.ws, "neg-corrupt-db")
        self.assertEqual(p["corrupt_database_count"], 1)
        self._assert_restore_rejected_clean(self.ws, "neg-corrupt-db", "neg-r4")
        # 混包：DB 来自另一份归档
        other = self._new_ws()
        self._fixture(other, runtime=True)
        self._backup(other, "other-b", runtime=True)
        v = self._clone(self.ws, "neg-base", "neg-mixed")
        (v / "database/profile.sqlite3").write_bytes(
            (other.root / "archives/other-b/database/profile.sqlite3").read_bytes()
        )
        with self.assertRaises(h.ArchiveVerificationError):
            h.verify_profile_archive(self.ws, "neg-mixed")
        self._assert_restore_rejected_clean(self.ws, "neg-mixed", "neg-r5")
        # 错绑完整组合（outfit_id/mapping_version/包/入口/摘要）逐项拒绝，且清单重签名也不能绕过
        binding_mutations = (
            ("digest", "active_digest", "f" * 64),
            ("outfit-id", "active_outfit_id", "wrong-outfit-id"),
            ("mapping", "active_mapping_version", "wrong-mapping-1"),
            ("package", "active_package_id", "syn-beta-outfit"),
            ("package-ver", "active_package_version", "2"),
            ("entry", "active_entry_route", "outfit/wrong.png"),
        )
        for idx, (tag, key, value) in enumerate(binding_mutations):
            name = f"neg-bind-{tag}"
            v = self._clone(self.ws, "neg-base", name)
            mobj = json.loads((v / "manifest.json").read_text())
            self.assertNotEqual(mobj["resources"]["bindings"][0][key], value)
            mobj["resources"]["bindings"][0][key] = value
            h._rewrite_manifest(v, mobj)
            with self.assertRaises(h.ArchiveVerificationError, msg=tag):
                h.verify_profile_archive(self.ws, name)
            try:
                p = h.preview_profile_archive(self.ws, name)
            except h.ProfileBackupError:
                p = None
            if p is not None:
                self.assertGreaterEqual(p["binding_conflict_count"], 1, tag)
                self.assertFalse(p["restorable"], tag)
            self._assert_restore_rejected_clean(self.ws, name, f"neg-r6-{idx}")
        # 显式错包包绑定并同步资源计数/共享引用后预览仍识别为绑定冲突，而验证/恢复拒绝
        pkg_mismatch_name = "neg-bind-package-consistent"
        v = self._clone(self.ws, "neg-base", pkg_mismatch_name)
        mobj = json.loads((v / "manifest.json").read_text())
        mobj["resources"]["bindings"][0]["active_package_id"] = "syn-beta-outfit"
        mobj["resources"]["shared_package_refs"] = ["syn-beta-outfit@1", "syn-shared-pet@1"]
        h._rewrite_manifest(v, mobj)
        with self.assertRaises(h.ArchiveVerificationError):
            h.verify_profile_archive(self.ws, pkg_mismatch_name)
        pm = h.preview_profile_archive(self.ws, pkg_mismatch_name)
        self.assertGreaterEqual(pm["binding_conflict_count"], 1)
        self.assertFalse(pm["restorable"])
        self._assert_restore_rejected_clean(self.ws, pkg_mismatch_name, "neg-rpkg")
        # 清单中未来/零/伪类型活跃代际拒绝（即使重签名）
        for idx, bad_gen in enumerate((3, 0, True, 1.0, "1")):
            name = f"neg-bind-gen-{idx}"
            v = self._clone(self.ws, "neg-base", name)
            mobj = json.loads((v / "manifest.json").read_text())
            mobj["resources"]["bindings"][1]["active_binding_generation"] = bad_gen
            h._rewrite_manifest(v, mobj)
            with self.assertRaises(h.ProfileBackupError, msg=repr(bad_gen)):
                h.verify_profile_archive(self.ws, name)
            self._assert_restore_rejected_clean(self.ws, name, f"neg-rg-{idx}")
        # 归档清单伪造版本信息/混淆人格与资料版本/重复键 NaN Infinity 均拒绝
        metadata_cases = {
            "m-version-fabricated": lambda m: m["version_info"].__setitem__(
                "application_version", {"status": "installed", "value": "1.2.3"}
            ),
            "m-version-probe": lambda m: m["version_info"].__setitem__("version_probe_performed", True),
            "m-persona-confused": lambda m: m["character_versions"][0].__setitem__("profile_version", 3),
            "m-persona-count": lambda m: m["character_versions"][0].__setitem__("latest_persona_version", 2),
            "m-persona-duplicate": lambda m: m["character_versions"][0].__setitem__("persona_versions", [1, 2, 2]),
        }
        for name, mutate in metadata_cases.items():
            v = self._clone(self.ws, "neg-base", name)
            mobj = json.loads((v / "manifest.json").read_text())
            mutate(mobj)
            h._rewrite_manifest(v, mobj)
            with self.assertRaises(h.ArchiveVerificationError, msg=name):
                h.verify_profile_archive(self.ws, name)
            self._assert_restore_rejected_clean(self.ws, name, "r-" + name)
        # 清单重复键/NaN/错类型/哈希漂移/缺字段
        base_raw = (self.ws.root / "archives/neg-base/manifest.json").read_text()
        cases = {
            "m-dup": base_raw.replace('"schema_version": 25,', '"schema_version": 25, "schema_version": 25,', 1),
            "m-nan": base_raw.replace('"total_bytes": 196', '"total_bytes": NaN', 1),
            "m-inf": base_raw.replace('"total_bytes": 196', '"total_bytes": Infinity', 1),
            "m-bool": base_raw.replace('"schema_version": 25,', '"schema_version": true,', 1),
        }
        for name, raw in cases.items():
            self.assertNotEqual(raw, base_raw, name)
            v = self._clone(self.ws, "neg-base", name)
            (v / "manifest.json").write_text(raw)
            (v / "manifest.sha256").write_text(h._sha256_bytes(raw.encode()) + "\n")
            with self.assertRaises(h.ProfileBackupError):
                h.verify_profile_archive(self.ws, name)
            self._assert_restore_rejected_clean(self.ws, name, "r-" + name)
        # 哈希漂移
        v = self._clone(self.ws, "neg-base", "m-sha")
        (v / "manifest.json").write_text(base_raw + " ")
        with self.assertRaises(h.ArchiveVerificationError):
            h.verify_profile_archive(self.ws, "m-sha")
        # 缺字段
        v = self._clone(self.ws, "neg-base", "m-missing")
        mobj = json.loads(base_raw)
        mobj.pop("watermarks")
        h._rewrite_manifest(v, mobj)
        with self.assertRaises(h.ArchiveVerificationError):
            h.verify_profile_archive(self.ws, "m-missing")
        # 重复键 JSON 解析直接拒绝（strict_json_loads）
        with self.assertRaises(Exception):
            cd.strict_json_loads('{"a":1,"a":2}')
        self.assertEqual(list(self.ws.db_root.glob("srest-*.sqlite3")), [])

    # 9
    def test_path_link_sidecar_sensitive_and_source_pollution_rejections(self) -> None:
        self._fixture()
        self._backup(name="poll-base")
        # 路径穿越清单
        v = self._clone(self.ws, "poll-base", "poll-traversal")
        mobj = json.loads((v / "manifest.json").read_text())
        pkg = mobj["resources"]["packages"][0]
        rel = next(iter(pkg["files"]))
        pkg["files"]["../escape.png"] = pkg["files"].pop(rel)
        h._rewrite_manifest(v, mobj)
        with self.assertRaises(h.ProfileBackupError):
            h.verify_profile_archive(self.ws, "poll-traversal")
        # 符号链接
        v = self._clone(self.ws, "poll-base", "poll-symlink")
        target_outside = self.ws.root / "outside.png"
        target_outside.write_bytes(b"outside-target")
        os.symlink(target_outside, v / "resources/packages/syn-shared-pet/1/textures/evil.png")
        with self.assertRaises(h.ProfileBackupError):
            h.verify_profile_archive(self.ws, "poll-symlink")
        self.assertEqual(target_outside.read_bytes(), b"outside-target")
        # 硬链接
        v = self._clone(self.ws, "poll-base", "poll-hardlink")
        hard_target = ws_hard = self.ws.root / "hard-target.png"
        hard_target.write_bytes(b"hard-target")
        hp = v / "resources/packages/syn-shared-pet/1/textures/shared.png"
        os.unlink(hp)
        os.link(hard_target, hp)
        with self.assertRaises(h.ProfileBackupError):
            h.verify_profile_archive(self.ws, "poll-hardlink")
        self.assertEqual(os.lstat(hard_target).st_nlink, 2)
        self.assertEqual(hard_target.read_bytes(), b"hard-target")
        # 旁文件（WAL/shm/journal 与隐藏文件）
        for suffix in ("-wal", "-shm", "-journal"):
            name = f"poll-side{suffix}"
            v = self._clone(self.ws, "poll-base", name)
            (v / ("database/profile.sqlite3" + suffix)).write_bytes(b"sidecar")
            with self.assertRaises(h.ProfileBackupError):
                h.verify_profile_archive(self.ws, name)
        v = self._clone(self.ws, "poll-base", "poll-hidden")
        (v / ".DS_Store").write_bytes(b"hidden")
        with self.assertRaises(h.ProfileBackupError):
            h.verify_profile_archive(self.ws, "poll-hidden")
        # 源资源敏感文件/额外文件/符号链接/硬链接污染均拒绝且不发布
        for kind in ("sensitive", "symlink", "hardlink"):
            ws2 = self._new_ws()
            info = self._fixture(ws2)
            root = ws2.root / "source_resources"
            if kind == "sensitive":
                p = root / "files/syn-shared-pet/1/model/credential.json"
                p.write_bytes(b'{"secret":"synthetic"}')
            elif kind == "symlink":
                outside = ws2.root / "outside.png"
                outside.write_bytes(b"outside")
                p = root / "files/syn-shared-pet/1/textures/shared.png"
                os.unlink(p)
                os.symlink(outside, p)
            else:
                outside = ws2.root / "outside.png"
                outside.write_bytes(b"outside")
                p = root / "files/syn-shared-pet/1/textures/shared.png"
                os.unlink(p)
                os.link(outside, p)
            with self.assertRaises(h.ProfileBackupError):
                h.create_profile_backup(ws2, "poll-source")
            self.assertFalse((ws2.root / "archives" / "poll-source").exists())
            self.assertFalse(list((ws2.root / "archives").glob(".*")) if (ws2.root / "archives").exists() else [])
            self.assertTrue(os.path.exists(info["source_db"]))

    # 10
    def test_source_change_during_capture_short_write_and_publish_interrupt_cleanup(self) -> None:
        ws1 = self._new_ws()
        info = self._fixture(ws1)
        change_file = ws1.root / "source_resources/files/syn-shared-pet/1/textures/shared.png"

        def mutate_resource(stage, *args):
            if stage == "after_resources":
                change_file.write_bytes(change_file.read_bytes() + b"changed")

        with self.assertRaises(h.SourceChangedError):
            h.create_profile_backup(ws1, "chg-res", hook=mutate_resource)
        self.assertFalse((ws1.root / "archives/chg-res").exists())
        self.assertEqual(list(ws1.db_root.glob("psnap-*.sqlite3")), [])
        self.assertEqual(list((ws1.root / "archives").glob(".*")), [])
        ws2 = self._new_ws()
        info2 = self._fixture(ws2)

        def mutate_db(stage, *args):
            if stage == "after_snapshot":
                c = sqlite3.connect(str(info2["source_db"]), isolation_level=None, timeout=0.5)
                try:
                    c.execute("UPDATE character_profiles SET description='采集期间提交变更' WHERE character_id='char-alpha'")
                finally:
                    c.close()

        with self.assertRaises(h.SourceChangedError):
            h.create_profile_backup(ws2, "chg-db", hook=mutate_db)
        self.assertFalse((ws2.root / "archives/chg-db").exists())
        self.assertEqual(list(ws2.db_root.glob("psnap-*.sqlite3")), [])
        # 短写循环处理：前若干次 os.write 仅写一半仍可成功完整出版
        ws3 = self._new_ws()
        self._fixture(ws3)
        real_write = h.os.write
        state = {"n": 0}

        def short_write(fd, data):
            state["n"] += 1
            if state["n"] in (2, 5):
                raw = bytes(data)
                return real_write(fd, raw[: max(1, len(raw) // 2)])
            return real_write(fd, data)

        with mock.patch.object(h.os, "write", side_effect=short_write):
            b = h.create_profile_backup(ws3, "short-ok")
        self.assertEqual(b["manifest"]["database"]["table_count"], 98)
        h.verify_profile_archive(ws3, "short-ok")
        self.assertGreaterEqual(state["n"], 5)
        # 写入失败清理：无半成品、无暂存、无归档
        ws4 = self._new_ws()
        self._fixture(ws4)
        fail_state = {"n": 0}

        def fail_write(fd, data):
            fail_state["n"] += 1
            if fail_state["n"] == 2:
                raise OSError("synthetic disk write failure")
            return real_write(fd, data)

        with mock.patch.object(h.os, "write", side_effect=fail_write):
            with self.assertRaises(h.ProfileBackupError):
                h.create_profile_backup(ws4, "write-fail")
        self.assertFalse((ws4.root / "archives/write-fail").exists())
        self.assertEqual(list(ws4.db_root.glob("psnap-*.sqlite3")), [])
        self.assertFalse(list((ws4.root / "archives").glob(".*")) if (ws4.root / "archives").exists() else [])
        # 发布中 KeyboardInterrupt：清理本轮部分链接/目录，不覆盖源
        ws5 = self._new_ws()
        self._fixture(ws5)
        source_sha = cd.sha256_file(ws5.db_root / "profile-source.sqlite3")
        orig_link = h.cd.publish_hardlink_no_overwrite
        calls = {"n": 0}

        def link_interrupt(src, dst):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyboardInterrupt()
            return orig_link(src, dst)

        with mock.patch.object(h.cd, "publish_hardlink_no_overwrite", side_effect=link_interrupt):
            with self.assertRaises(KeyboardInterrupt):
                h.create_profile_backup(ws5, "interrupt-pub")
        self.assertFalse((ws5.root / "archives/interrupt-pub").exists())
        self.assertFalse(list((ws5.root / "archives").glob(".*")))
        self.assertEqual(cd.sha256_file(ws5.db_root / "profile-source.sqlite3"), source_sha)
        self.assertEqual(list(ws5.db_root.glob("psnap-*.sqlite3")), [])

    # 11
    def test_space_preflight_restore_interruption_and_partial_publish_cleanup(self) -> None:
        self._fixture()
        self._backup(name="sp-base")
        with self.assertRaises(h.DiskSpaceError):
            h.create_profile_backup(self.ws, "sp-b", free_bytes_fn=lambda: 1)
        self.assertFalse((self.ws.root / "archives/sp-b").exists())
        self.assertFalse(list(self.ws.db_root.glob("psnap-*.sqlite3")))
        with self.assertRaises(h.DiskSpaceError):
            h.restore_profile_archive(self.ws, "sp-base", "sp-r", free_bytes_fn=lambda: 0)
        self.assertFalse((self.ws.db_root / "sp-r.sqlite3").exists())
        self.assertFalse((self.ws.root / "restored_resources/sp-r").exists())
        # 恢复暂存后中断
        def interrupt_restore(stage, *args):
            if stage == "after_staging":
                raise RuntimeError("interrupt restore")

        with self.assertRaises(h.ProfileBackupError):
            h.restore_profile_archive(self.ws, "sp-base", "int-r", hook=interrupt_restore)
        self.assertFalse((self.ws.db_root / "int-r.sqlite3").exists())
        self.assertFalse((self.ws.root / "restored_resources/int-r").exists())
        self.assertEqual(list(self.ws.db_root.glob("srest-*.sqlite3")), [])
        self.assertFalse(list((self.ws.root / "restored_resources").glob(".staging-*")) if (self.ws.root / "restored_resources").exists() else [])
        # 恢复发布到数据库阶段迟到目标：清理已发布资源目录，保留迟到文件
        late = self.ws.db_root / "late-r.sqlite3"
        done = {"v": False}

        def late_hook(stage, *args):
            if stage == "before_link" and not done["v"]:
                done["v"] = True
                late.write_bytes(b"synthetic-late-db")

        with self.assertRaises(h.RestoreError):
            h.restore_profile_archive(self.ws, "sp-base", "late-r", hook=late_hook)
        self.assertEqual(late.read_bytes(), b"synthetic-late-db")
        self.assertFalse((self.ws.root / "restored_resources/late-r").exists())
        self.assertEqual(list(self.ws.db_root.glob("srest-*.sqlite3")), [])
        late.unlink()
        # 既有归档保持且无关 sentinel 文件/工作区不被清理
        sentinel_ws = self._new_ws()
        sentinel_file = d32._create_json_sentinel(sentinel_ws, "keep.json", {"keep": True})
        keep_sha = cd.sha256_file(sentinel_file)
        local_sentinel = self.ws.root / "keep-local.txt"
        local_sentinel.write_bytes(b"keep-local")
        before = h._tree_hash(self.ws.root / "archives/sp-base")
        with self.assertRaises(h.ProfileBackupError):
            h.create_profile_backup(self.ws, "sp-base")
        self.assertEqual(h._tree_hash(self.ws.root / "archives/sp-base"), before)
        self.assertEqual(cd.sha256_file(sentinel_file), keep_sha)
        self.assertEqual(local_sentinel.read_bytes(), b"keep-local")
        self.assertTrue(os.path.isdir(sentinel_ws.root))

    # 12
    def test_publish_competition_existing_late_results_and_sentinel_preservation(self) -> None:
        self._fixture()
        self._backup(name="comp-base")
        base_dir = self.ws.root / "archives/comp-base"
        base_sha = h._tree_hash(base_dir)
        src_sha = cd.sha256_file(self.ws.db_root / "profile-source.sqlite3")
        res_sig = h._scan_source_resources(self.ws)["signature"]
        # 同名归档竞争不覆盖
        with self.assertRaises(h.ProfileBackupError):
            h.create_profile_backup(self.ws, "comp-base")
        self.assertEqual(h._tree_hash(base_dir), base_sha)
        # 发布前迟到目标目录保留
        def late_dir(stage, *args):
            if stage == "before_publish":
                p = self.ws.root / "archives/comp-late"
                p.mkdir()
                (p / "late.txt").write_bytes(b"late-dir")

        with self.assertRaises(h.ProfileBackupError):
            h.create_profile_backup(self.ws, "comp-late", hook=late_dir)
        self.assertEqual((self.ws.root / "archives/comp-late/late.txt").read_bytes(), b"late-dir")
        self.assertFalse(list((self.ws.root / "archives").glob(".staging-*")))
        # 发布链接期间迟到文件保留；我方不完整文件被清理
        def late_file(stage, *args):
            if stage == "before_link":
                p = self.ws.root / "archives/comp-partial"
                if p.exists():
                    (p / "late-side.dat").write_bytes(b"late-side")

        with self.assertRaises(h.ProfileBackupError):
            h.create_profile_backup(self.ws, "comp-partial", hook=late_file)
        self.assertEqual((self.ws.root / "archives/comp-partial/late-side.dat").read_bytes(), b"late-side")
        self.assertEqual(list((self.ws.root / "archives/comp-partial").glob("manifest.json")), [])
        self.assertEqual(list((self.ws.root / "archives/comp-partial").glob("database")), [])
        # 恢复目标目录迟到结果保留且不发布数据库
        late_restore_dir = self.ws.root / "restored_resources/comp-r"

        def late_restore(stage, *args):
            if stage == "before_publish":
                late_restore_dir.mkdir(parents=True, exist_ok=True)
                (late_restore_dir / "late.txt").write_bytes(b"late-restore")

        with self.assertRaises(h.ProfileBackupError):
            h.restore_profile_archive(self.ws, "comp-base", "comp-r", hook=late_restore)
        self.assertEqual((late_restore_dir / "late.txt").read_bytes(), b"late-restore")
        self.assertFalse((self.ws.db_root / "comp-r.sqlite3").exists())
        self.assertEqual(list(self.ws.db_root.glob("srest-*.sqlite3")), [])
        self.assertFalse(list((self.ws.root / "restored_resources").glob(".staging-*")))
        # 源与既有归档保持，无关 sentinel 工作区保持
        self.assertEqual(cd.sha256_file(self.ws.db_root / "profile-source.sqlite3"), src_sha)
        self.assertEqual(h._scan_source_resources(self.ws)["signature"], res_sig)
        self.assertEqual(h._tree_hash(base_dir), base_sha)
        sentinel = self._new_ws()
        sf = d32._create_json_sentinel(sentinel, "s.json", {"ok": True})
        ssha = cd.sha256_file(sf)
        self.assertTrue(sf.exists())
        self.assertEqual(cd.sha256_file(sf), ssha)

    # 13
    def test_excluded_categories_synthetic_resource_contract_and_no_credentials(self) -> None:
        self._fixture()
        # 工作区放置会被误当敏感资料的合成文件：不应进入归档/清单/恢复资源
        (self.ws.root / "credentials.json").write_bytes(b'{"secret":"synthetic-outside-resource-root"}')
        (self.ws.root / "device.key").write_bytes(b"SYNTHETIC-PRIVATE-KEY-OUTSIDE")
        backup = self._backup(name="ex-b")
        manifest = backup["manifest"]
        self.assertEqual(manifest["scope"]["excluded_categories"], list(h.EXCLUDED_CATEGORIES))
        for excluded in ("credentials", "provider_api_keys", "refresh_tokens", "device_private_keys", "os_permissions", "dsh_profile", "device_pairings"):
            self.assertIn(excluded, manifest["scope"]["excluded_categories"])
        self.assertEqual(manifest["missing_dependencies"], [])
        self.assertTrue(manifest["synthetic_only"])
        self.assertEqual(manifest["version_info"], h.VERSION_INFO)
        self.assertFalse(manifest["version_info"]["version_probe_performed"])
        for key in ("application_version", "core_version", "api_version", "dsh_version"):
            self.assertEqual(
                manifest["version_info"][key],
                {"status": "not_applicable_synthetic_workspace", "value": None},
            )
        self.assertEqual(
            manifest["character_versions"],
            [
                {"character_id": "char-alpha", "profile_version": 2, "persona_versions": [1, 2, 3], "latest_persona_version": 3},
                {"character_id": "char-beta", "profile_version": 3, "persona_versions": [1, 2], "latest_persona_version": 2},
            ],
        )
        self.assertNotEqual(manifest["character_versions"][0]["profile_version"], manifest["character_versions"][0]["latest_persona_version"])
        self.assertNotEqual(manifest["character_versions"][1]["profile_version"], manifest["character_versions"][1]["latest_persona_version"])
        archive_dir = self.ws.root / "archives/ex-b"
        names = []
        for cur, dirs, files in os.walk(archive_dir):
            names.extend(files)
        lower = " ".join(names).lower()
        for bad in ("credential", "secret", ".key", ".pem", "pairing", "token"):
            self.assertNotIn(bad, lower)
        self.assertFalse(any(n.endswith(("-wal", "-shm", "-journal")) for n in names))
        # 资源包严格遵循资产清单契约字段且只允许合成测试分发目标/扩展
        for package in manifest["resources"]["packages"]:
            self.assertEqual(set(package), set(h.PACKAGE_MANIFEST_KEYS))
            self.assertEqual(package["runtime_compatibility"], "spike-b-1")
            self.assertEqual(package["dependencies"], [])
            self.assertEqual(package["distribution_targets"], ["test"])
            self.assertEqual(package["platform_compatibility"], ["test"])
            self.assertTrue(package["license"].startswith("LicenseRef-Synthetic"))
            self.assertTrue(package["rights_evidence"].startswith("synthetic"))
            self.assertEqual(set(package["capabilities"]), set(h.SYNTHETIC_CAPABILITY_KEYS))
            self.assertRegex(package["capabilities"]["synthetic_fixture"], h.SAFE_KEY_RE)
            self.assertRegex(package["capabilities"]["outfit_id"], h.SAFE_KEY_RE)
            self.assertRegex(package["capabilities"]["mapping_version"], h.SAFE_KEY_RE)
            for rel in package["files"]:
                self.assertTrue(rel.endswith(h.ALLOWED_MEDIA_EXT))
        # 清单与资源文件逐字节复制，不含任何外部凭据文件
        h.verify_profile_archive(self.ws, "ex-b")
        p = h.preview_profile_archive(self.ws, "ex-b")
        self.assertTrue(p["credentials_excluded"])
        self.assertFalse(p["credentials_included"])
        self.assertTrue(p["historical_grants_activated"] is False)
        self.assertTrue(p["version_info_marked_not_applicable"])
        self.assertFalse(p["version_probe_performed"])
        self.assertTrue(p["character_version_records_verified"])
        self.assertTrue(p["quarantined"])
        self.assertTrue(p["requires_watermark_merge"])
        self.assertFalse(p["authority_verified"])
        self.assertFalse(p["scope_watermark_merged"])
        # 敏感文件名/扩展名在契约校验层被拒绝
        for rel in ("credentials.json", "model/device.key", "model/token.png", "model/pairing.json"):
            spec = copy.deepcopy(h._synthetic_package_specs()[0]["manifest"])
            spec["files"][rel] = {"size": 1, "sha256": "0" * 64}
            spec["size"] += 1
            with self.assertRaises(h.ResourceError):
                h.validate_package_manifest(spec)
        # 不实现自创加密：清单/归档格式无加密声明，只标记未实现
        ref = h.load_reference_manifest()
        self.assertIn("not_implemented", ref["encryption_status"])
        self.assertNotIn("encrypted", json.dumps(manifest, sort_keys=True).lower())

    # 14
    def test_report_validator_redaction_cli_and_failure_report(self) -> None:
        sentinel_ws = self._new_ws()
        sf = d32._create_json_sentinel(sentinel_ws, "keep-sentinel.json", {"keep": True})
        ssha = cd.sha256_file(sf)
        proc = subprocess.run(
            [sys.executable, "-B", "-W", "error", str(HERE / "profile_backup_drill.py"), "drill"],
            cwd=str(d32.REPO_ROOT), capture_output=True, text=True, timeout=180,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        report = json.loads(proc.stdout)
        h.validate_profile_backup_report(report)
        self.assertEqual(report["format"], h.REPORT_FORMAT)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["cleanup"]["workspace_removed"])
        self.assertEqual(report["cleanup"]["cleanup_scope"], "current_drill_workspaces_only")
        self.assertEqual(set(report["scenarios"]), set(h.SCENARIO_NAMES))
        self.assertEqual(report["limits"], list(h.FIXED_LIMITS))
        for name in h.SCENARIO_NAMES:
            item = report["scenarios"][name]
            self.assertTrue(item["passed"])
            self.assertEqual(set(item["checks"]), set(h.SCENARIO_CHECKS[name]))
            self.assertEqual(item["summary"], h.EXPECTED_SCENARIO_SUMMARIES[name])
        serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
        self.assertNotIn("/", serialized)
        self.assertNotIn("\\", serialized)
        self.assertTrue(serialized.isascii())
        for token in ("char-alpha", "syn-", "mem-", "conv-", "SELECT", "CREATE", "sqlite", "profile-source"):
            self.assertNotIn(token, serialized)
        # 失败报告可校验
        failure = h._failure_report()
        h.validate_profile_backup_report(failure)
        self.assertEqual(failure["status"], "failed")
        self.assertFalse(failure["cleanup"]["workspace_removed"])
        # 篡改报告各层拒绝
        def bad_report(mutator):
            r = json.loads(json.dumps(report))
            mutator(r)
            with self.assertRaises(h.ProfileBackupError):
                h.validate_profile_backup_report(r)

        bad_report(lambda r: r.__setitem__("format", "bad"))
        bad_report(lambda r: r.__setitem__("extra", 1))
        bad_report(lambda r: r["scenarios"].pop(h.SCENARIO_NAMES[0]))
        bad_report(lambda r: r["scenarios"][h.SCENARIO_NAMES[0]].__setitem__("passed", False))
        bad_report(lambda r: r["scenarios"][h.SCENARIO_NAMES[0]]["checks"].__setitem__("cleanup_ok", False))
        bad_report(lambda r: r["scenarios"][h.SCENARIO_NAMES[0]]["summary"].__setitem__("pure_reference_checks", 2))
        bad_report(lambda r: r["cleanup"].__setitem__("workspace_removed", False))
        bad_report(lambda r: r["cleanup"].__setitem__("cleanup_scope", "all_workspaces"))
        bad_report(lambda r: r.__setitem__("duration_ms", float("nan")))
        # 报告严格 JSON 与脱敏：解析复验、拒绝重复键/NaN/越界，预览仅固定代码/计数/布尔
        parsed = cd.strict_json_loads(serialized)
        self.assertEqual(parsed["format"], h.REPORT_FORMAT)
        for strict_bad in (
            '{"a":1,"a":2}',
            '{"a":NaN}',
            '{"a":Infinity}',
        ):
            with self.assertRaises(ValueError):
                cd.strict_json_loads(strict_bad)
        with self.assertRaises(ValueError):
            json.dumps({"x": float("nan")}, ensure_ascii=False, allow_nan=False)
        self._fixture()
        self._backup(name="sanitize-b")
        for tw in (
            None,
            {"tombstone_max_seq": 0, "revoked_perception_grant_max_version": 0},
            {"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 1},
            {"tombstone_max_seq": 2, "revoked_perception_grant_max_version": 3},
            {"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 4},
        ):
            preview = h.preview_profile_archive(self.ws, "sanitize-b", trusted_watermarks=tw)
            dumped = json.dumps(preview, ensure_ascii=False, sort_keys=True, allow_nan=False)
            cd.strict_json_loads(dumped)
            self.assertTrue(dumped.isascii())
            self.assertNotIn("/", dumped)
            self.assertNotIn("\\", dumped)
            for token in ("char-alpha", "char-beta", "syn-", "mem-", "conv-", "SELECT", "sqlite", "profile-source", "outfit/alpha", "synthetic-"):
                self.assertNotIn(token, dumped)
            self.assertTrue(preview["quarantined"])
            self.assertTrue(preview["requires_watermark_merge"])
            self.assertFalse(preview["restorable"])
            self.assertFalse(preview["authority_verified"])
            self.assertFalse(preview["activation_allowed"])
            self.assertFalse(preview["offline_activation"])
            self.assertFalse(preview["scope_watermark_merged"])
            self.assertFalse(preview["scope_watermark_merge_verified"])
            self.assertFalse(preview["per_character_watermark_verified"])
            self.assertTrue(preview["scope_watermark_verification_pending"])
            self.assertTrue(preview["authority_verification_pending"])
            self.assertTrue(preview["version_info_marked_not_applicable"])
            self.assertFalse(preview["version_probe_performed"])
            self.assertTrue(preview["character_version_records_verified"])
        # CLI 错误脱敏、无缩写、无外部路径参数
        for argv in (
            ["dri"], ["drill", "extra"], ["test", "--bogus", "secret-cli-token"],
            ["test", "--jso"], ["drill", "--bogus", "secret-cli-token"],
            ["drill", "/tmp/outside"],
        ):
            bad = subprocess.run(
                [sys.executable, "-B", "-W", "error", str(HERE / "profile_backup_drill.py"), *argv],
                cwd=str(d32.REPO_ROOT), capture_output=True, text=True, timeout=20,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.assertEqual(bad.returncode, 2, argv)
            self.assertEqual(bad.stderr, "")
            obj = json.loads(bad.stdout)
            h.validate_profile_backup_report(obj)
            self.assertEqual(obj["status"], "failed")
            self.assertNotIn("secret-cli-token", bad.stdout)
            self.assertNotIn(str(d32.REPO_ROOT), bad.stdout)
        self.assertEqual(cd.sha256_file(sf), ssha)
        self.assertTrue(os.path.isdir(sentinel_ws.root))

    # 15
    def test_cleanup_scope_no_app_import_static_public_code_boundaries(self) -> None:
        # 模块不导入应用/核心，不执行升级/激活/加密，复用 D02/D32/D33/common
        source = Path(h.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import aetheria_m0", source)
        self.assertNotIn("from aetheria_m0", source)
        self.assertNotIn("upload.ultrahardcore.net", source)
        self.assertNotIn("mac-server-data-relay", source)
        self.assertNotIn(("/" + "Volumes/"), source)
        self.assertIn("import app_schema_audit_drill as d32", source)
        self.assertIn("import historical_migration_drill as d33", source)
        self.assertIn("import migration_drill as md", source)
        self.assertTrue(h.POLICY_NAME.startswith("synthetic_local_test_only"))
        self.assertIn("no_encryption", " ".join(h.FIXED_LIMITS))
        # 本地合成夹具/归档/恢复全部位于本轮自建 `.runtime/sch-*` 内；清理仅当前工作区
        temp_ws = self._new_ws()
        sentinel_ws = self._new_ws()
        sf = d32._create_json_sentinel(sentinel_ws, "keep.json", {"keep": True})
        ssha = cd.sha256_file(sf)
        self._fixture(temp_ws)
        self._backup(temp_ws, "clean-b")
        self.assertTrue(str(temp_ws.root).startswith(str(h.RUNTIME_DIR)))
        temp_ws.cleanup()
        self.assertFalse(os.path.lexists(temp_ws.root))
        self.assertTrue(os.path.isdir(sentinel_ws.root))
        self.assertEqual(cd.sha256_file(sf), ssha)
        # 源夹具仅含公开合成 ID/字段，无本机绝对路径/凭据
        audit = h.verify_reference()
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["issues"], [])
        self.assertIn("not_implemented", audit["encryption_status"])
        self.assertEqual(audit["a_line_contract_files_verified"], 3)
        self.assertEqual(audit["a_line_contract_checks_verified"], 8)
        # 公开文件/README 不新增本机绝对路径或私有素材；README 已验证环境行仅保留分支/基线
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        self.assertNotIn(("/" + "Volumes/"), readme)
        self.assertNotIn(("worktrees/" + "dsh-d01"), readme)
        self.assertIn("D34 基线 `84ed13480f738df0a8824ea185976e14736e68d6`", readme)
        self.assertIn("分支 `lgw/dsh-d01`", readme)
        manifest = h.load_reference_manifest()
        manifest_text = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
        self.assertNotIn(("/" + "Volumes/"), manifest_text)
        self.assertNotIn(("worktrees/" + "dsh-d01"), manifest_text)
        self.assertNotIn(str(d32.REPO_ROOT), Path(__file__).read_text(encoding="utf-8"))
        self.assertNotIn(("/" + "Volumes/"), source)


if __name__ == "__main__":
    unittest.main()
