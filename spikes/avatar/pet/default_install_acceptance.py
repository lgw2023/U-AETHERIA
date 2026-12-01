"""Finite private ZIP verification, publication and recovery checks using a local original."""
import argparse
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
from unittest.mock import patch
from uuid import uuid4
import zipfile

import default_install as assets
from outfit_link import OutfitLink
from portraits import DEFAULT, PORTRAITS, read_portrait
from static_outfits import StaticPackages
from workshop import INDEX, read_workshop


def exercise(source, output):
    results = {}
    output.mkdir(parents=True, exist_ok=False)

    def record(name, **fields):
        results[name] = fields
        (output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))

    with tempfile.TemporaryDirectory(prefix="ds-", dir="/tmp") as temp, ExitStack() as cleanup:
        state = Path(temp)
        selected = state / "selected.zip"
        shutil.copyfile(source, selected)
        link = OutfitLink(None, "local-avatar", StaticPackages(state / "static-packages"))
        cleanup.callback(link.close)
        task, diagnostics = link.importer, link.diagnostics
        private, fallback = state / assets.ROOT, state / "missing"
        owner = str(uuid4())
        with assets.startup_source(state, fallback) as root:
            assert root == fallback
            diagnostics.startup(root, None, {}, {})
        (state/assets.LOCK).touch(mode=0o600)
        with assets.startup_source(state, fallback) as root:
            assert root == fallback
        record("empty-lock", registered=assets.registered(private), root=str(fallback))

        def start(path=selected, outfit="default"):
            body = dict(owner=owner, import_id=str(uuid4()), sample=str(path), outfit=outfit)
            assert task.start(body)["task"]["import_id"] == body["import_id"]
            return body

        def finish(expected):
            task.worker.join(30)
            row = task.snapshot()
            assert not task.worker.is_alive() and row["stage"] == expected, row
            receipt = json.loads((state / "deepseek-install-receipt.json").read_bytes())
            assert receipt["import_id"] == row["import_id"] and receipt["stage"] == expected
            return row

        def stamps():
            return {k: (os.stat(private/k).st_ino, os.stat(private/k).st_mtime_ns) for k in assets.CONTENTS}
        invalid = state / "wrong.zip"
        with zipfile.ZipFile(invalid, "w") as archive:
            archive.writestr("extra.txt", "wrong archive")
        start(invalid)
        record("wrong-archive", outcome=finish("failed"))
        with selected.open("r+b") as stream:
            stream.write(b"invalid")
        start()
        record("changed-digest", outcome=finish("failed"))
        assert not private.exists()
        shutil.copyfile(source, selected)
        start()
        first = finish("complete")
        before = stamps()
        with zipfile.ZipFile(selected) as archive:
            assert all((private/k).read_bytes() == archive.read(assets.TOP + "/" + k) for k in assets.FILES)
        assert {str(p.relative_to(private)) for p in private.rglob("*") if p.is_file()} == assets.CONTENTS.keys()
        assert diagnostics.report("default", "poll")["restart_required"]
        record("first", receipt=first, snapshot=diagnostics.loaded)
        start()
        row = finish("complete")
        assert before == stamps() and row["reused"] == 26
        record("healthy", receipt=row)
        with assets.startup_source(state, fallback) as root:
            assert root == private
            workshop, media = read_workshop(DEFAULT, root)
            diagnostics.startup(root, read_portrait(DEFAULT, root), workshop, media)
        assert len(workshop["clips"]) == 7 and len(workshop["expressions"]) == 8
        diagnostics.report("default", "check")
        for action in ("replace", "rewrite", "cancel"):
            waiting = threading.Event()
            update = task.update
            def observe(**fields):
                update(**fields)
                if fields.get("stage") == "wait":
                    waiting.set()
            with (state/assets.LOCK).open("rb") as lock, patch.object(task, "update", observe):
                fcntl.flock(lock, fcntl.LOCK_EX)
                handle = start()
                assert waiting.wait(10)
                assert "error" in task.start({**handle, "outfit": "base"})
                assert diagnostics.report("default", "check")["status"] == "结果已过期"
                if action == "replace":
                    sibling = state / "replacement.zip"
                    shutil.copyfile(source, sibling)
                    sibling.replace(selected)
                elif action == "rewrite":
                    with selected.open("r+b") as stream:
                        stream.write(b"changed")
                else:
                    task.cancel(handle)
                row = finish("cancelled" if action == "cancel" else "failed")
            assert stamps() == before
            shutil.copyfile(source, selected)
            record(action, outcome=row)
        missing = PORTRAITS[DEFAULT][0]
        (private/missing).unlink()
        (private/INDEX).write_bytes(b"damaged")
        (private/assets.MANIFEST).unlink()
        report = diagnostics.report("default", "check")
        assert report["status"] == "需处理" and report["loaded"]["idle"]
        assert report["installation_record"] == "未安装"
        record("damage", report=report)
        publish = assets.publish
        def fail_second(root, name, data):
            if name == INDEX:
                raise OSError("injected write failure")
            publish(root, name, data)
        with patch.object(assets, "publish", fail_second):
            start()
            record("partial-write-failure", outcome=finish("failed"))
        assert diagnostics.report("default", "check")["status"] == "需处理"
        start()
        row = finish("complete")
        assert set(row["installed"]) == {assets.MANIFEST, INDEX}
        assert all(before[k] == stamps()[k] for k in before if k not in (assets.MANIFEST, INDEX, missing))
        report = diagnostics.report("default", "check")
        assert report["status"] == "已就绪" and not report["restart_required"]
        record("retry", outcome=row, report=report)
        start()
        task.close()
        record("close", outcome=finish("cancelled"))
        shutil.rmtree(private)
        with assets.startup_source(state, fallback) as root:
            assert root == private and not read_portrait(DEFAULT, root)
        record("removed-installation", registered=assets.registered(private), selected=str(root))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    exercise(options.zip, options.output)
