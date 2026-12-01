"""One local import per launcher. Core bindings and renderer requests have no role here."""
from hashlib import sha256
import json
from pathlib import Path
from threading import Event, Lock, Thread
from uuid import UUID

from pet import qiguang_sample as base, qiguang_joined_work_sample as work, qiguang_full_work_sample as complete
from default_install import install as install_default
from sample_archive import GUIDANCE, sample_input
from static_outfits import needs_repair, replace_file


def stamp(path):
    info = path.lstat()
    return info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns, info.st_mtime_ns


def inventory(path, full=False):
    if full:
        root = path.parent
        top = complete.descriptor(complete.source_rows())
        complete.require_files(root, {"sample.json", "motion", "expressions"})
        complete.require_files(root / "expressions", {Path(p).name for p in top["expressions"].values()
                                                     if p.startswith("expressions/")})
        child = root / top["motion"]
        base.require(not child.parent.is_symlink(), "motion must be a direct directory")
        return (stamp(root), stamp(path), stamp(child.parent), stamp(child), stamp(child.parent / "images"),
                stamp(root / "expressions"), inventory(child),
                {name: stamp(root / name) for name in top["expressions"].values()})
    # Cover even the approved source routes unused by this runtime. Bound the preflight
    # walk independently of the verifier's later closed-inventory checks.
    directory = path.parent / "images"
    base.require(not directory.is_symlink(), "images must be a direct directory")
    result = {}
    for image in directory.iterdir():
        base.require(len(result) < 43, "unexpected source files")
        result[image.name] = stamp(image)
    return result


class OutfitImport:
    def __init__(self, packages, expressions, motions):
        self.static, self.expressions, self.motions = packages, expressions, motions
        self.lock = Lock()
        self.state = {}
        self.worker = None
        self.stop = Event()
        self.closed = False
        self.sequence = 0

    def update(self, **fields):
        with self.lock:
            self.sequence += 1
            self.state.update(fields, sequence=self.sequence)

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def start(self, body):
        owner, import_id = (str(UUID(body[k])) for k in ("owner", "import_id"))
        outfit, path = body["outfit"], Path(body["sample"])
        is_zip = path.suffix.lower() == ".zip"
        base.require(path.is_absolute() and ((outfit == "default" and is_zip) or
                     (outfit in self.motions and (is_zip or path.name == "sample.json"))), GUIDANCE)
        with self.lock:
            if self.closed:
                raise ValueError("启动器已关闭")
            if self.worker and self.worker.is_alive():
                return {"error": "上一项安装仍在收尾", "task": dict(self.state)}
            try:
                identity = stamp(path)
            except OSError:
                identity = None
            self.sequence += 1
            self.state = dict(owner=owner, import_id=import_id, outfit=outfit, stage="archive" if is_zip else "verify",
                              input_type="zip" if is_zip else "manifest", input_name=path.name,
                              running=True, sequence=self.sequence, components={})
            self.stop = Event()
            self.worker = Thread(target=self.run_default if outfit == "default" else self.run, args=(outfit, path, identity), daemon=True)
            self.worker.start()
            return {"task": dict(self.state)}

    def cancel(self, body):
        with self.lock:
            if (self.state.get("running") and self.state["import_id"] == body["import_id"]
                    and self.state["owner"] == body["owner"].lower()):
                self.stop.set()
            return {"task": dict(self.state)}

    def close(self):
        with self.lock:
            self.closed = True
            self.stop.set()
            worker = self.worker
        if worker:
            worker.join()

    def checkpoint(self):
        if self.stop.is_set():
            raise InterruptedError("取消安装")

    def run_default(self, outfit, path, identity):
        def checkpoint():
            self.checkpoint()
            base.require(identity is not None and identity == stamp(path), "所选 ZIP 已改变或无法读取")

        try:
            checkpoint()
            receipt = install_default(self.static.root.parent, path, self.update, checkpoint)
            result = dict(stage="complete", **receipt)
        except Exception as exc:
            result = dict(stage="cancelled" if isinstance(exc, InterruptedError) else "failed",
                          error=str(exc) or type(exc).__name__)
        try:
            receipt = {**self.snapshot(), **result, "running": False}
            replace_file(self.static.root.parent / "deepseek-install-receipt.json",
                         json.dumps(receipt, ensure_ascii=False).encode())
        except OSError as exc:
            result = dict(stage="failed", error=f"安装回执写入失败 · {exc}")
        self.update(running=False, **result)

    def run(self, outfit, path, identity):
        motion = self.motions[outfit]
        checks = {"static": lambda: self.static.read(outfit)}
        pack = self.expressions[outfit]
        if outfit == "base":
            checks["expressions"] = lambda: pack.image(pack.neutral)
        checks["motion"] = motion.read
        components = {}
        stage, error = "complete", ""

        def checkpoint():
            self.checkpoint()
            base.require(identity is not None and identity == stamp(path), "所选输入文件已改变或无法读取")

        try:
            checkpoint()
            with sample_input(path, outfit, self.update, checkpoint) as sample:
                self.update(stage="verify")
                self.install(outfit, sample, stamp(sample), checks, components, checkpoint)
        except Exception as exc:
            # Worker exceptions must always release admission and produce a visible receipt.
            stage = "cancelled" if isinstance(exc, InterruptedError) else "failed"
            error = str(exc) or type(exc).__name__
            for key, read in checks.items():
                if key not in components:
                    components[key] = "pending" if needs_repair(read) else "ready"
        finally:
            self.update(stage=stage, error=error, running=False, components=dict(components))

    def install(self, outfit, path, manifest_identity, checks, components, checkpoint):
        motion, pack = self.motions[outfit], self.expressions[outfit]
        full = outfit == "work" and json.loads(base._regular_bytes(path, limit=2 << 20)).get("schema") == complete.SCHEMA
        if full:
            checks["expressions"] = lambda: pack.image(pack.neutral)
        before = inventory(path, full)
        source = path
        if full:
            expression_manifest, manifest = complete.verify_sample(path, checkpoint=checkpoint)
            source = path.parent / expression_manifest["motion"]
        else:
            manifest = (base if outfit == "base" else work).verify_sample(path, checkpoint=checkpoint)
            expression_manifest = manifest
        checkpoint()
        provenance = manifest["provenance"]
        receipt = dict(schema=expression_manifest["schema"], sample_commit=manifest["source_commit"],
                       manifest_sha256=sha256(base._regular_bytes(path, limit=2 << 20)).hexdigest(),
                       source_indexes=provenance.get("source_indexes") or provenance.get("review_index"))
        if full:
            receipt.update(motion_manifest_sha256=sha256(base._regular_bytes(source, limit=2 << 20)).hexdigest(),
                           expression_index_sha256=expression_manifest["expression_index_sha256"])
        self.update(stage="prepare", **receipt)
        static = self.static.prepare(outfit, source, manifest)
        publish = {"static": lambda: self.static.publish(outfit, static)}
        if "expressions" in checks:
            checkpoint()
            expressions, _ = pack.prepare(path, expression_manifest, static[0])
            publish["expressions"] = lambda: replace_file(pack.path, expressions)
        checkpoint()
        data, _ = motion.prepare(source, manifest, static[0])
        publish["motion"] = lambda: replace_file(motion.path, data)
        checkpoint()
        base.require(manifest_identity == stamp(path) and before == inventory(path, full), "准备期间样本已改变")
        self.update(stage="wait")
        with self.static.install_lock(outfit, self.stop, checkpoint=checkpoint):
            checkpoint()
            base.require(manifest_identity == stamp(path) and before == inventory(path, full), "等待安装期间样本已改变")
            for key, read in checks.items():
                checkpoint()
                self.update(stage="check", target=key)
                if needs_repair(read):
                    checkpoint()
                    self.update(stage="publish", target=key)
                    try:
                        publish[key]()
                        read()
                    except Exception:
                        components[key] = "failed"
                        raise
                    components[key] = "installed"
                else:
                    components[key] = "reused"
                self.update(components=dict(components))
            if outfit == "work" and not full:
                self.update(existing_expressions="pending" if needs_repair(lambda: pack.image(pack.neutral)) else "ready")
