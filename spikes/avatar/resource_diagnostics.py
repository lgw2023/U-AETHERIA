"""Local read-only reports for the three registered appearances."""
from concurrent.futures import Future
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import re
import stat
from threading import Lock
from xml.parsers.expat import ExpatError

from aetheria_m0.outfits import package
from default_install import CONTENTS, LOCK, MANIFEST, REGISTRY, ROOT, registered
from portraits import PACK, DEFAULT, PORTRAITS
from work_motion import image_sources
from workshop import CLIPS, INDEX, INDEX_HASH

READY, MISSING, INVALID, DEPENDENCY, STALE = "已就绪", "未安装", "组件校验失败", "依赖未就绪", "结果已过期"
NAMES = {"default": "默认 DeepSeek", "base": "栖光基础装", "work": "栖光工作装"}
FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
ERRORS = (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, RecursionError, ExpatError, plistlib.InvalidFileException)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@contextmanager
def parent(root, name):
    fd = os.open(root, FLAGS | os.O_DIRECTORY)
    try:
        for part in Path(name).parts[:-1]:
            child = os.open(part, FLAGS | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd, Path(name).name
    finally:
        os.close(fd)


def identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_mode)


def stamp(root, name):
    try:
        with parent(root, name) as (directory, leaf):
            return identity(os.stat(leaf, dir_fd=directory, follow_symlinks=False))
    except FileNotFoundError:
        return None
    except OSError as exc:
        return ("error", exc.errno)


class Changed(Exception):
    pass


def checked_file(root, name, before, limit, verify):
    row = {"path": str(root / name), "status": INVALID}
    if before and len(before) == 6 and stat.S_ISREG(before[-1]):
        row.update(bytes=before[2], modified_ns=before[3], file_identity=before)
    try:
        with parent(root, name) as (directory, leaf):
            with os.fdopen(os.open(leaf, FLAGS, dir_fd=directory), "rb") as stream:
                observed = identity(os.fstat(stream.fileno()))
                if observed != before:
                    raise Changed()
                size = observed[2]
                if not stat.S_ISREG(observed[-1]):
                    raise ValueError("不是普通文件")
                if size > limit:
                    raise ValueError(f"文件超过 {limit} 字节上限")
                data = stream.read(size + 1)
                if len(data) != size or identity(os.fstat(stream.fileno())) != observed:
                    raise Changed()
                row["file_sha256"] = sha256(data).hexdigest()
                row.update(verify(data, row["file_sha256"]) or {})
                row["status"] = READY
    except FileNotFoundError:
        row.update(status=MISSING, reason="未找到文件")
    except PermissionError:
        row["reason"] = "没有读取权限"
    except ERRORS as exc:
        row["reason"] = str(exc)[:180] or "无法解析文件"
    return row


def expected(digest):
    def verify(_, measured):
        if measured != digest:
            raise ValueError("原文件 SHA-256 与登记不符")
    return verify


def ledger_fields(record):
    indexes = record.get("source_indexes")
    def valid_index(key, value):
        return (isinstance(key, str) and re.fullmatch(r"docs/[A-Za-z0-9_./-]{1,140}\.json", key)
                and ".." not in key and isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value))
    indexes = ({k: v for k, v in indexes.items() if valid_index(k, v)}
               if isinstance(indexes, dict) and len(indexes) <= 16 else {})
    commit = record.get("source_commit")
    intake = record.get("intake")
    retained = {}
    if isinstance(intake, dict):
        for key in ("id", "status"):
            value = intake.get(key)
            if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,96}", value):
                retained[key] = value
        matches = intake.get("matches")
        if isinstance(matches, list):
            retained["matches"] = [dict(filename=m["filename"], sha256=m["sha256"]) for m in matches[:8]
                if isinstance(m, dict) and isinstance(m.get("filename"), str)
                and re.fullmatch(r"[\w.-]{1,120}\.png", m["filename"])
                and isinstance(m.get("sha256"), str) and re.fullmatch("[a-f0-9]{64}", m["sha256"])]
    fields = {"source_indexes": bool(indexes), "source_commit": isinstance(commit, str) and bool(re.fullmatch("[a-f0-9]{40}", commit)),
              "intake": bool(retained.get("id") and retained.get("matches"))}
    field_status = {key: ("已留存" if valid else "记录异常" if key in record else "未记录") for key, valid in fields.items()}
    return dict(origin="install.json（安装留存）", field_status=field_status, source_indexes=indexes or None,
                source_commit=commit if isinstance(commit, str) and re.fullmatch("[a-f0-9]{40}", commit) else None,
                intake=retained or None, attribution=None, usage_scope=None)


def check_history(files):
    reused = sum(f["cached"] for f in files)
    usage = "复用缓存" if reused == len(files) else "部分复用" if reused else "本次读取"
    return dict(checked_at=max(f["checked_at"] for f in files), cache_usage=usage)


def component(key, title, files, repair, **fields):
    failures = [f for f in files if f["status"] != READY]
    status = INVALID if any(f["status"] == INVALID for f in failures) else MISSING if failures else READY
    reason = "、".join(Path(f["path"]).name + " " + f["reason"] for f in failures)
    return dict(id=key, title=title, status=status, reason=reason or "所需文件已核验",
                repair=repair, files=[f["path"] for f in files], **check_history(files), **fields)


class ResourceDiagnostics:
    def __init__(self, static, expressions, motions):
        self.static, self.expressions, self.motions = static, expressions, motions
        self.private = static.root.parent / ROOT
        self.art = PACK
        self.loaded = {}
        self.cache = {}
        self.pending = {}
        self.closed = False
        self.lock = Lock()
        self.counts = {k: dict(scans=0, full_reads=0, explicit=0, joined=0) for k in NAMES}

    def close(self):
        with self.lock:
            self.closed = True
            running = tuple(self.pending.values())
        for task in running:
            task.result()
        self.cache.clear()

    def startup(self, root, portrait, workshop, media, fallback_label="外部精选目录"):
        self.art = Path(root)
        self.loaded = dict(root=str(root), source="私有安装" if self.art == self.private else fallback_label, checked_at=now(), idle=portrait is not None,
                           expressions=workshop.get("expressions", []),
                           clips=[clip["name"] for clip in workshop.get("clips", [])],
                           accepted_routes=sorted(media), idle_sha256=PORTRAITS[DEFAULT][1] if portrait else None)

    def inventory(self, card):
        if card == "default":
            names = [INDEX, *(r["path"] for r in REGISTRY["files"])]
            if self.art == self.private or registered(self.private):
                return self.private, [*names, MANIFEST], None
            return self.art, names, None
        root = self.static.root.parent
        directory = self.static.directory(package(card)).relative_to(root)
        return root, [directory / "install.json", directory / "portrait.png",
                      self.expressions[card].path.relative_to(root), self.motions[card].path.relative_to(root)], directory / ".install.lock"

    @contextmanager
    def guard(self, root, lock):
        # The first installation may create the lock. Include its identity in the
        # before/after inventory too, so this race cannot publish a mixed result.
        fd = None
        if lock:
            try:
                with parent(root, lock) as (directory, leaf):
                    fd = os.open(leaf, FLAGS, dir_fd=directory)
            except FileNotFoundError:
                pass
        try:
            if fd is not None:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise Changed()
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            yield
        finally:
            if fd is not None:
                os.close(fd)

    def report(self, card, mode):
        if card not in NAMES or mode not in ("open", "refresh", "check", "poll"):
            raise ValueError("未知的资源检查范围")
        while True:
            with self.lock:
                if self.closed:
                    raise ValueError("资源诊断已结束")
                task = self.pending.get(card)
                if task is None:
                    task = self.pending[card] = Future()
                    break
                self.counts[card]["joined"] += 1
            result, fully_checked = task.result()
            if mode != "check" or fully_checked:
                return result
            # A light refresh or partial poll cannot serve an explicit full check.
        try:
            result, verified = self.inspect(card, mode)
        except BaseException as exc:
            with self.lock:
                del self.pending[card]
                task.set_exception(exc)
            raise
        with self.lock:
            del self.pending[card]
            task.set_result((result, verified))
        return result

    def inspect(self, card, mode):
        self.counts[card]["explicit"] += int(mode == "check")
        root, names, lock = self.inventory(card)
        lock_root = root
        private = card == "default" and root == self.private
        if card == "default":
            lock_root, lock = self.private.parent, LOCK
        def stamps():
            return (*[stamp(root, n) for n in names], stamp(lock_root, lock), root)
        cached = self.cache.get(card)
        header = dict(report_version=1, card=card, title=NAMES[card], scope=[str(root / n) for n in names])
        if card == "default":
            header.update(loaded=self.loaded, disk_source="私有安装" if private else "外部精选目录")
        stale = dict(**header, status=STALE, reason="资源正在更新或文件身份已变化，请重新检查。",
                     checked_at=cached[1]["checked_at"] if cached else None, cached=False, components=[], files=[])
        if cached:
            stale.update(components=[{**c, "status": STALE, "cache_usage": "上次记录", "reason": stale["reason"]} for c in cached[1]["components"]])
        try:
            with self.guard(lock_root, lock):
                before = stamps()
                if mode != "check" and cached:
                    if before == cached[0]:
                        previous = cached[1]
                        if mode == "poll":
                            return previous, False
                        return {**previous, "cached": True,
                                "files": [{**f, "cached": True} for f in previous["files"]],
                                "components": [{**c, "cache_usage": "复用缓存"} for c in previous["components"]]}, False
                    if mode in ("refresh", "open"):
                        return stale, False
                if mode == "refresh":
                    return stale, False
                counts = self.counts[card]
                counts["scans"] += 1
                def read(i, limit, verify):
                    if mode != "check" and cached and before[-1] == cached[0][-1] and before[i] == cached[0][i]:
                        return {**cached[1]["files"][i], "cached": True}
                    row = checked_file(root, names[i], before[i], limit, verify)
                    counts["full_reads"] += int("file_sha256" in row)
                    return {**row, "checked_at": now(), "cached": False}
                files, components, extra = self.default(read) if card == "default" else self.outfit(card, read)
                if private:
                    size, digest = CONTENTS[MANIFEST]
                    record = read(len(files), size, expected(digest))
                    files.append(record)
                    extra["installation_record"] = record["status"]
                if before != stamps() or root != self.inventory(card)[0]:
                    raise Changed()
                report = dict(**header, **extra, status=READY if all(c["status"] == READY for c in components)
                              and all(f["status"] == READY for f in files) else "需处理",
                              checked_at=now(), cached=False, files=files, components=components,
                              local_file_bytes=sum(f.get("bytes", 0) for f in files))
                if card == "default":
                    report["restart_required"] = bool(private and report["status"] == READY and
                        (self.art != self.private or not self.loaded.get("idle") or
                         len(self.loaded["expressions"]) != 8 or len(self.loaded["clips"]) != 7))
                self.cache[card] = before, report
                return report, mode == "check"
        except (Changed, OSError):
            return stale, mode == "check"

    def disk_summary(self):
        report = self.report("default", "poll")
        if report["status"] == STALE:
            return "磁盘资源正在更新，请稍后检查"
        if report["disk_source"] != "私有安装":
            return "私有安装 · 未安装"
        if report["status"] != READY:
            return "私有安装 · 需要修复，请查看资源详情"
        if report["restart_required"]:
            return "磁盘资源就绪。资源已安装，请退出并重新打开应用载入"
        return "磁盘资源就绪 · 本次运行已从私有安装载入"

    def outfit(self, card, read):
        spec = package(card)
        exp, motion = self.expressions[card], self.motions[card]
        def ledger(data, _):
            record = self.static.validate_record(json.loads(data), spec)
            return {"source_record": ledger_fields(record)}
        def png(data, _):
            self.static.checked(data, spec)
        def unpack(data, pack):
            try:
                record = plistlib.loads(data)
                # Each embedded original (including the neutral) is hash pinned.
                # The disk static dependency gets its own independent result.
                pack.validate_content(record, None)
            except (plistlib.InvalidFileException, ExpatError) as exc:
                raise ValueError("无法解析 plist") from exc
            except ERRORS as exc:
                raise ValueError(f"包内容校验失败 · {str(exc)[:120]}") from exc
            return record
        def expression(data, _):
            unpack(data, exp)
        def action(data, _):
            record = unpack(data, motion)
            recipe = record["spec"]
            return dict(sample_commit=record["sample_commit"], source_indexes=recipe["indexes"],
                        originals_bytes=sum(p["bytes"] for p in image_sources(recipe)),
                        phases=len(recipe["phases"]), duration_ms=sum(p["ms"] for p in recipe["phases"]))
        book, image = read(0, 96 << 20, ledger), read(1, 96 << 20, png)
        expressions = read(2, exp.limit, expression)
        movement = read(3, motion.motion.limit, action)
        repair = "在本卡「安装或修复整套资源…」选择" + ("基础装 C03 完整样本。" if card == "base" else "工作装完整样本，可补齐三表情。")
        static = component("static", exp.neutral + " 静态入口", [book, image], repair,
                           package_id=spec["package_id"], version=spec["package_version"], entry=spec["entry_route"],
                           expected_png_sha256=spec["digest"])
        faces = component("expressions", "全身八表情" if card == "base" else "全身三表情", [expressions], repair,
                          package_id=exp.spec["package_id"], version=exp.spec["version"], entry=sorted(exp.ids),
                          canonical_spec_sha256=exp.identity, dependency=spec["entry_route"],
                          unique_images=len(exp.ids), originals_bytes=sum(e["bytes"] for e in exp.spec["entries"]),
                          source_record=dict(origin="表情 plist 固定规格", review_index_sha256=exp.spec["review_index_sha256"],
                                             installed_at=None, sample_commit=None))
        title = f"{motion.motion.title} · {motion.motion.phases} 相位／{8360 if card == 'base' else 2820} ms"
        clip = component("motion", title, [movement], repair, package_id=motion.motion.id, version="1",
                         entry=motion.motion.id, canonical_spec_sha256=motion.motion.digest,
                         unique_images=motion.motion.images, dependency=spec["entry_route"], source_origin="动作 plist 样本制包记录")
        for c, file in ((faces, expressions), (clip, movement)):
            c.update(check_history([file, book, image]))
        for c, noun in ((faces, "表情包"), (clip, "动作包")):
            if c["status"] == READY and static["status"] != READY:
                c.update(status=DEPENDENCY, reason=f"已找到并核验{noun}；{static['title']}未就绪")
        for c, reason in ((static, f"安装账本和 {exp.neutral} 原 PNG 已核验"),
                          (faces, f"{len(exp.ids)} 幅表情原图和包规格已核验"),
                          (clip, f"{motion.motion.images} 幅唯一原图和动作规格已核验")):
            if c["status"] == READY:
                c["reason"] = reason
        return [book, image, expressions, movement], [static, faces, clip], {}

    def default(self, read):
        index = read(0, 96 << 20, expected(INDEX_HASH))
        files, by_stem = [index], {}
        needed = set()
        board = None
        for i, registered in enumerate(REGISTRY["files"], 1):
            row = read(i, 96 << 20, expected(registered["sha256"]))
            row = {**row, "registered": registered}
            files.append(row)
            if registered["asset_type"] == "expression_board":
                board = row
            elif registered["asset_type"] == "action_frame":
                by_stem[Path(registered["path"]).stem] = row
        idle = by_stem[Path(PORTRAITS[DEFAULT][0]).stem]
        repair = "在默认卡选择「安装或修复默认资源…」，磁盘就绪后退出并重新打开应用。"
        def part(key, title, rows, dependencies=()):
            needed.update(r["path"] for r in rows)
            c = component(key, title, rows, repair, dependencies=[r["path"] for r in dependencies])
            c.update(check_history([*rows, *dependencies]))
            if c["status"] == READY:
                for dep in dependencies:
                    if dep["status"] != READY:
                        c.update(status=DEPENDENCY, reason=Path(dep["path"]).name + " " + dep["reason"])
                        break
            if c["status"] == READY:
                c["reason"] = f"{len(rows)} 件原图已核验"
            return c
        components = [part("idle", "全身待机", [idle]), part("expressions", "八种半身表情 · 一张表情板", [board], [index])]
        for title, steps, durations in CLIPS:
            rows = [by_stem[s] for s in dict.fromkeys(steps)]
            hold = durations == (0,)
            components.append(part(title, "静态等待" if hold else title, rows, [index] if hold else [index, idle]))
        unrelated = [r for r in files[1:] if r["path"] not in needed and r["status"] != READY]
        inventory_note = ("附加登记原件　" + "、".join(Path(r["path"]).name + " " + r["reason"] for r in unrelated)
                          if unrelated else "")
        return files, components, dict(package=package("default"), source_record=REGISTRY["source"], inventory_note=inventory_note,
            registered_archive_bytes=REGISTRY["archive_bytes"], registered_archive_sha256=REGISTRY["archive_sha256"],
            registered_file_count=len(files)-1, registered_local_bytes=sum(r.get("bytes", 0) for r in files[1:]),
            capability_file_count=len(needed), capability_local_bytes=sum(r.get("bytes", 0) for r in files if r["path"] in needed),
            index_path=INDEX, index_sha256=INDEX_HASH)
