"""Exercise the signed native discovery window using isolated profiles and Keychain accounts."""
import argparse
import asyncio
from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from uuid import uuid4

from aetheria_m0 import discovery_credentials as config
from aetheria_m0.identity import Scope
from credential_acceptance import scan
from credential_signing_acceptance import InstalledWindow, codesign, cold
from local_app_acceptance import ipc, until
from m0.tests.integration import gone
from m0.tests.provider import provider
from proactive_installed import followup_residency, renderer_controls

PROVIDERS = {"dashscope":"阿里云百炼", "openai":"OpenAI"}
EMPTY_ENV = {"huawei_dashscope":"", "OPENAI_API_KEY":""}
ENV = {"huawei_dashscope":"a37-legacy-dashscope-fixture", "OPENAI_API_KEY":"a37-legacy-openai-fixture"}


class DiscoveryWindow(InstalledWindow):
    def act(self, action, *args, value=None):
        return super().act("discovery-" + action, *args, value=value)

    def open(self, launcher):
        launcher.press("记忆发现服务…")
        self.wait("记忆发现")

    def stop(self):
        self.wait("停止本应用的连接后")
        self.press("停止本机连接并管理发现服务")
        self.wait("自有连接已停止")

    def review(self, service, model=None):
        choice = PROVIDERS[service]
        if self.labels().get("selection") != choice:
            self.act("select", choice)
            self.wait("提供方或模型已调整")
            until(self.labels, lambda row: row.get("selection") == choice)
        if model:
            self.act("model", model)
        self.press("核对发现服务目标")
        snapshot = self.wait(config.PROVIDERS[service][0])
        assert any("凭据来源 · 钥匙串" in line for line in snapshot["labels"])
        if model:
            assert any(model in line for line in snapshot["labels"])
        return snapshot


def status(core):
    return ipc(core, "status")


def discovery_status(core, expected):
    return until(lambda: status(core)["memory_api_service"], lambda row: row["credential_state"] == expected)


def totals(core):
    with closing(sqlite3.connect((core / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        return dict(schema=db.execute("PRAGMA user_version").fetchone()[0],
                    attempts=db.execute("SELECT count(*) FROM continuous_attempts").fetchone()[0],
                    sources=db.execute("SELECT count(*) FROM cognition_opportunities").fetchone()[0],
                    text_admissions=db.execute("SELECT count(*) FROM live_admissions").fetchone()[0],
                    grants=db.execute("SELECT count(*) FROM continuous_grants").fetchone()[0],
                    enabled=db.execute("SELECT count(*) FROM continuous_grants WHERE enabled=1").fetchone()[0])


def settled(core, pids):
    assert not (core / "host.sock").exists()
    for pid in pids:
        asyncio.run(gone(pid))


def save_key(window, key):
    window.act("input", value=key.encode("ascii"))
    window.press("保存或替换发现凭据")
    window.wait("发现凭据已保存")


def connect(window, launcher, core, expected):
    window.press("重新连接")
    launcher.wait("已连接 · live Host")
    return discovery_status(core, expected)


def raw_process(pid):
    return subprocess.check_output(["/bin/ps", "-Eww", "-p", str(pid), "-o", "command="])


def status_without_leaks(core, launcher, keys, app, helper):
    state = status(core)
    pids = [state["host_pid"], state["core_pid"], *state.get("perception_helper_pids", {}).values()]
    renderer, _, _ = renderer_controls(app, launcher.labels()["pid"], helper)
    pids.append(renderer)
    assert not state["dsh_pid"]
    for pid in pids:
        env = raw_process(pid)
        assert not any(key.encode() in env for key in [*keys, *ENV.values()])
        assert b"AETHERIA_DISCOVERY_PIPE_FD=" not in env or pid in (state["host_pid"], state["core_pid"])
    return pids


def grant_native(core, launcher, app, helper, scope, recipient, *, authorize, revoke=False):
    launcher.press("角色、文字服务与会话…")
    _, act, press = renderer_controls(app, launcher.labels()["pid"], helper)
    press("inspect")
    press("press", "角色记忆")
    memory = "角色记忆"
    press("companion-press", memory, "持续认知…")

    def choose(action):
        press("companion-choice", memory, "持续认知操作", action)
        press("companion-press", memory, "执行所选操作")

    if ipc(core, "cognition_status", **scope._asdict())["mode"] == "closed":
        choose("开启本机来源登记")
    choose("核对云端完整消息授权…")
    review = until(lambda: act("companion-state", memory), lambda row: row and any(
        "授权云端 API 发现待审记忆" in label for label in row["labels"]))
    labels = "\n".join(review["labels"])
    assert recipient["messages_url"] in labels and recipient["model"] in labels
    if authorize:
        assert press("companion-press", memory, "授权未来新消息")
        until(lambda: totals(core), lambda count: count["enabled"] == 1)
        if revoke:
            choose("撤销后台模型授权")
            until(lambda: totals(core), lambda count: count["enabled"] == 0)
        press("companion-press", memory, "返回记忆")
    else:
        press("companion-press", memory, "取消")
        assert totals(core)["enabled"] == 0
    press("close-window", memory)
    press("close-window", "快捷聊天")
    return labels


@contextmanager
def external_host(runtime, core):
    env = {name: os.environ[name] for name in ("HOME","PATH","TMPDIR") if name in os.environ}
    env.update(ENV)
    with subprocess.Popen([sys.executable, "-S", "-E", "-B", "-m", "aetheria_m0", "--state", core,
                           "start", "--adapter", "mock"], cwd=runtime, env=env) as host:
        try:
            def connected():
                try:
                    return status(core)
                except (OSError, EOFError):
                    return {}
            until(connected, lambda row: row.get("host_pid") == host.pid and row.get("core_pid"))
            yield host
        finally:
            host.terminate()
            assert host.wait(timeout=15) == 0


def run(opts):
    os.umask(0o077)
    out, app = opts.output.resolve(), opts.app.resolve()
    out.mkdir()
    home, core = out / "home", out / "db"
    home.mkdir()
    native = DiscoveryWindow(app, opts.control)
    keys = [f"a37-fixture-{uuid4().hex}" for _ in range(3)]
    phase = {}
    cdhash = codesign(app)
    accounts = []
    keychain_touched = set()
    helper = out / "pet-control"
    subprocess.run(["xcrun","clang","-fobjc-arc", Path(__file__).resolve().parents[1] / "tests/ContextResetControl.m",
                    "-framework","AppKit","-framework","ApplicationServices","-o",helper], check=True)
    with provider() as endpoint:
        try:
            with cold(app, opts.control, home, core, fixture_env=EMPTY_ENV) as launcher:
                phase["fresh"] = discovery_status(core, "unconfigured")
                assert totals(core) == dict(schema=25, attempts=0, sources=0, text_admissions=0, grants=0, enabled=0)
                owner = ipc(core, "owner")
                character = ipc(core, "character_create", profile={"display_name":"发现验收角色"})["character_id"]
                conversation = ipc(core, "conversation_create", character_id=character)["conversation_id"]
                scope = Scope(owner["owner_id"], character, conversation)
                profile = json.loads((home / "Library/Application Support/U-AETHERIA/Local/profile.json").read_text())
                (Path(profile["ui"]) / "chat-binding.json").write_text(json.dumps(dict(core=str(core), **scope._asdict())))
                accounts = [config.account(config.target({k:owner[k] for k in ("owner_id", "host_id")}, name)) for name in PROVIDERS]
                native.open(launcher)
                fresh = native.wait("尚未配置")
                assert fresh["selection"] == PROVIDERS["openai"]
                native.act("close")
                assert not (core / config.CONFIG).exists()
                native.open(launcher)
                native.stop()
                native.review("dashscope")
                native.act("input", value=keys[0].encode())
                native.act("close")
                launcher.press("保存并连接")
                launcher.wait("已连接 · live Host")
                assert not (core / config.CONFIG).exists()
                native.open(launcher)
                native.stop()
                native.act("model", "invalid model")
                native.press("核对发现服务目标")
                native.wait("核对模型名称")
                native.review("dashscope", "deepseek-v4.1-flash")
                with (core / "host.lock").open("a") as other:
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    native.press("仅保存发现服务设置")
                    native.wait("已有运行中的 Host")
                    assert not (core / config.CONFIG).exists()
                native.review("dashscope")
                keychain_touched.add("dashscope")
                save_key(native, keys[0])
                phase["dashscope"] = connect(native, launcher, core, "ready")
                assert totals(core)["grants"] == 0
                phase["cancelled_review"] = grant_native(core, launcher, app, helper, scope, phase["dashscope"]["recipient"], authorize=False)
                if opts.resident_seconds:
                    state = status(core)
                    pids = dict(bootstrap=launcher.labels()["pid"], renderer=status_without_leaks(core, launcher, keys, app, helper)[-1],
                                host=state["host_pid"], core=state["core_pid"])
                    phase["processes_checked"] = [pids["renderer"], pids["host"], pids["core"],
                                                   *state.get("perception_helper_pids", {}).values()]
                    phase["residency"] = followup_residency(opts, out, core, pids, endpoint)
                    native.open(launcher)
                    native.stop()
                    native.review("dashscope")
                    native.press("移除发现凭据")
                    native.wait("发现凭据已移除")
                    keychain_touched.discard("dashscope")
                elif opts.smoke:
                    native.open(launcher)
                    native.stop()
                    native.review("dashscope")
                    native.press("移除发现凭据")
                    native.wait("发现凭据已移除")
                    keychain_touched.discard("dashscope")
                    phase["removed"] = connect(native, launcher, core, "missing")
                else:
                    phase["authorized_review"] = grant_native(core, launcher, app, helper, scope, phase["dashscope"]["recipient"], authorize=True)
                    native.open(launcher)
                    native.stop()
                    native.review("dashscope", "a37-fixture-new-model")
                    native.press("仅保存发现服务设置")
                    native.wait("发现配置已保存")
                    phase["model_changed"] = connect(native, launcher, core, "ready")
                    assert totals(core)["enabled"] == 0
                    native.open(launcher)
                    native.stop()
                    native.review("dashscope")
                    save_key(native, keys[1])
                    phase["replacement"] = connect(native, launcher, core, "ready")
                    native.open(launcher)
                    native.stop()
                    native.review("dashscope")
                    native.press("移除发现凭据")
                    native.wait("发现凭据已移除")
                    keychain_touched.discard("dashscope")
                    phase["removed"] = connect(native, launcher, core, "missing")
                    native.open(launcher)
                    native.stop()
                    native.review("openai")
                    keychain_touched.add("openai")
                    save_key(native, keys[2])
                    phase["openai"] = connect(native, launcher, core, "ready")
                    assert totals(core)["grants"] == 1 and totals(core)["enabled"] == 0
                    phase["openai_review_and_revoke"] = grant_native(
                        core, launcher, app, helper, scope, phase["openai"]["recipient"], authorize=True, revoke=True)
                    assert totals(core)["grants"] == 2 and totals(core)["enabled"] == 0
            if not opts.smoke and not opts.resident_seconds:
                with cold(app, opts.control, home, core, fixture_env=ENV) as launcher:
                    phase["managed_with_legacy_environment"] = discovery_status(core, "ready")
                    assert phase["managed_with_legacy_environment"]["source"] == "keychain"
                    phase["processes_checked"] = status_without_leaks(core, launcher, keys, app, helper)
                if opts.updated:
                    updated = opts.updated.resolve()
                    updated_hash = codesign(updated)
                    assert updated_hash != cdhash
                    with cold(updated, opts.control, home, core, fixture_env=ENV) as launcher:
                        state = status(core)["memory_api_service"]
                        assert state["source"] == "keychain" and state["credential_state"] in ("ready", "missing")
                        assert state["recipient"] == phase["openai"]["recipient"]
                        assert totals(core)["enabled"] == 0
                        phase["signed_update"] = {**state, "original_cdhash":cdhash, "updated_cdhash":updated_hash}
                peer = out / "peer"
                peer_home = out / "peer-home"
                peer_home.mkdir()
                with cold(app, opts.control, peer_home, peer, fixture_env=EMPTY_ENV):
                    pass
                for file in (config.CONFIG, config.MANAGED):
                    shutil.copy2(core / file, peer / file)
                with cold(app, opts.control, peer_home, peer, fixture_env=ENV):
                    phase["wrong_profile"] = discovery_status(peer, "invalid")
                    assert totals(peer)["grants"] == 0
                with cold(app, opts.control, home, core, fixture_env=ENV) as launcher:
                    native.open(launcher)
                    native.stop()
                    native.review("openai")
                    native.press("移除发现凭据")
                    native.wait("发现凭据已移除")
                    keychain_touched.discard("openai")
                    phase["no_fallback"] = connect(native, launcher, core, "missing")
                runtime = app / "Contents/Resources/runtime"
                external = out / "ext"
                with external_host(runtime, external) as host:
                    with cold(app, opts.control, home, external, attach=True, adapter="mock") as launcher:
                        native.open(launcher)
                        view = native.wait("外部 Host 管理")
                        assert not view["buttons"]["停止本机连接并管理发现服务"]
                        labels = "\n".join(view["labels"])
                        assert view["selection"] == PROVIDERS["openai"]
                        assert config.PROVIDERS["openai"][0] in labels and "gpt-6.3-astra" in labels
                        assert status(external)["host_pid"] == host.pid
                    assert host.poll() is None and not (external / config.MANAGED).exists()
                if opts.older:
                    with external_host(opts.older / "Contents/Resources/runtime", out / "old") as host:
                        with cold(app, opts.control, home, out / "old", attach=True, adapter="mock") as launcher:
                            native.open(launcher)
                            phase["older_external"] = native.wait("外部 Host 管理")
                            assert not phase["older_external"]["buttons"]["停止本机连接并管理发现服务"]
                            assert status(out / "old").get("memory_api_service") is None
                        assert host.poll() is None
        finally:
            (out / "progress.json").write_text(json.dumps(phase,ensure_ascii=False,indent=2))
            for name in sorted(keychain_touched):
                with cold(app, opts.control, home, core, fixture_env=EMPTY_ENV) as launcher:
                    native.open(launcher)
                    native.stop()
                    view = native.review(name)
                    if view["buttons"]["移除发现凭据"]:
                        native.press("移除发现凭据")
                        native.wait("发现凭据已移除")
                    else:
                        assert any("缺少凭据" in label for label in view["labels"])
        assert not endpoint.requests
    assert all(totals(core)[key] == 0 for key in ("attempts","sources","text_admissions","enabled"))
    receipt = json.loads((home / "Library/Application Support/U-AETHERIA/Local/launcher-exit.json").read_text())
    assert receipt["status"] == 0
    pids = {receipt["bootstrap_pid"], receipt["launcher_pid"]}
    pids.update(phase.get("processes_checked", ()))
    settled(core, pids)
    result = dict(states=phase, source=json.loads((app / "Contents/Resources/build.json").read_text())["source"],
                  app=str(app), cdhash=cdhash, accounts=accounts, counters=totals(core),
                  files_scanned=scan([out, app],keys), real_provider_http=0, loopback_http=0,
                  pids_gone=sorted(pids), host_socket_gone=True)
    (out / "summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("app","output","control"):
        cli.add_argument("--" + name, type=Path, required=True)
    cli.add_argument("--older", type=Path)
    cli.add_argument("--updated", type=Path)
    cli.add_argument("--smoke", action="store_true")
    cli.add_argument("--resident-seconds", type=int, default=0)
    run(cli.parse_args())
