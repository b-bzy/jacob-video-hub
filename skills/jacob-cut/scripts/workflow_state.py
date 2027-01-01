"""Dependency and content tracking. No stage is certified merely by finding files."""

import getpass
import hashlib
from datetime import datetime, timezone
from pathlib import Path

from check_plan import ERRORS, require
from review_inputs import check_timeline, task_version
from workflow_checks import inspect, source_words
from workflow_dependencies import (
    audio_inputs,
    clock_parts,
    external_files,
    fingerprint,
    lock,
    progress_inputs,
    timeline_slice,
)
from workflow_project import GUIDES, SCHEMA, graph, load, save, validate


def evidence(text):
    return isinstance(text, str) and text.strip().lower() not in {
        "",
        "ok",
        "通过",
        "待核",
        "待复核",
        "无",
        "未通过",
        "待确认",
        "todo",
        "tbd",
        "...",
    }


class Workflow:
    def __init__(self, root):
        self.root = root.resolve()
        self.project = load(root / "project.json")
        self.style = load(root / "style.json")
        require(
            self.project.get("schema") == SCHEMA,
            "旧工程请在 v9.0.0-p0 续剪，迁移须另建目录逐项复核",
        )
        pin = root / "versions.lock"
        require(pin.is_file() and not pin.is_symlink(), "缺工程原始版本锁或版本锁为链接")
        self.pin = load(pin)
        runtime = lock()
        require(
            self.pin["content"] == runtime["content"]
            and self.pin["release"] == runtime["release"],
            "运行版本变化，恢复工程版本锁对应的原版 " + str(self.pin.get("commit")),
        )
        validate(self.project, self.style)
        self.graph = graph(self.project, self.style)
        self.state = load(root / "state.json")
        require(self.state["schema"] == SCHEMA, "状态版本不兼容")
        self.records = self.state["stages"]
        self.cache = {}

    def digest(self, path):
        path = path.resolve()
        stat = path.stat()
        require(path.is_file() and stat.st_size > 0, "文件为空 " + str(path))
        key = path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
        if key not in self.cache:
            with path.open("rb") as fh:
                self.cache[key] = hashlib.file_digest(fh, "sha256").hexdigest()
        return self.cache[key]

    def source(self):
        from project_source import verified

        return verified(self.root, self.project, self.digest)

    def snapshot(self, name, extra):
        stage = self.graph[name]
        hashes = external_files(self.root, stage.config, self.digest)
        kind, _, view = name.partition(":")
        clock = load(self.root / "正文.json")
        projection = None
        if kind == "layout" and "storyboard" in stage.deps:
            from semantic_bridge import dependency

            projection = dependency(self.root, self.project, self.style, clock, view)
            hashes["语义构图"] = projection
        if kind == "progress":
            bar = load(self.root / view / "进度条.json")
            hashes["进度依赖"] = fingerprint(
                [
                    clock["chapters"],
                    progress_inputs(self.root, bar, clock),
                    self.digest(Path(bar["font"])),
                ]
            )
        if kind == "broll":
            hashes["批准声音"] = fingerprint(
                audio_inputs(self.root, self.digest, include_visual=True)
            )
        if kind == "head":
            from head_delivery import package, visual_only

            if visual_only(self.style["head"]):
                hashes["片头模块"] = fingerprint(
                    package(self.style["head"]["directory"])
                )
        if kind == "mix":
            hashes["音效事件"] = fingerprint(audio_inputs(self.root, self.digest))
        if kind == "storyboard":
            ref = load(self.root / "任务.json")["timeline"]
            hashes["台词版本"] = (
                fingerprint(timeline_slice(clock))
                if ref.get("scope") == "speech-v1"
                else self.digest(self.root / "正文.json")
            )
        if kind == "subtitle":
            hashes["原声词表"] = fingerprint(
                [clock["words"], clock.get("timing_basis")]
            )
        for rel in [*stage.files, *extra]:
            path = (self.root / rel).resolve()
            require(path.is_relative_to(self.root), "产物须保存在工程目录内 " + rel)
            hashes[rel] = self.digest(path)
        if name == "roughcut":
            from screen_guard import POLICY, REFERENCE, active

            if active(self.root):
                policy = self.root / POLICY
                hashes[POLICY] = self.digest(policy)
                if load(policy).get("masks"):
                    reference = self.root / REFERENCE
                    require(not reference.is_symlink(), "录屏参照不能是链接")
                    hashes[REFERENCE] = self.digest(reference)
            hashes["剪辑记录"] = fingerprint(clock_parts(clock))
            anchors = self.root / "内容保留.json"
            if anchors.is_file():
                hashes["内容保留"] = self.digest(anchors)
            hashes["原片"] = self.digest(self.source())
            if self.project["profile"] == "master" and self.project["goal"] in (
                "review",
                "compose",
                "roughcut",
            ):
                transcript = source_words(self.root)
                hashes["原声听审词表"] = self.digest(transcript) if transcript else None
                hashes["粗剪听审原词"] = fingerprint(clock.get("words", []))
        if name.startswith("review:"):
            hashes["验收标准"] = self.digest(
                Path(__file__).resolve().parents[1] / "references/08-checklist.md"
            )
            if self.project["profile"] == "master":
                transcript = source_words(self.root)
                hashes["听审原片词表"] = self.digest(transcript) if transcript else None
                hashes["听审正文词表"] = self.digest(self.root / "正文.json")
        return {
            "config": fingerprint(stage.config),
            "files": hashes,
            "inputs": {
                k: (
                    fingerprint(clock_parts(clock))
                    if k == "timeline"
                    else projection
                    if projection is not None and k == "storyboard"
                    else fingerprint(self.records[k]["snapshot"])
                )
                for k in stage.deps
            },
        }

    def status(self):
        from partner_trial import availability

        modules = availability(self.project, self.style)
        rows = {}
        try:
            source = {
                "status": "verified",
                "path": str(self.source()),
                "sha256": self.project["source_sha256"],
            }
        except ERRORS as exc:
            source = {
                "status": "unavailable",
                "reason": str(exc),
                "sha256": self.project["source_sha256"],
            }
        for name, stage in self.graph.items():
            old = self.records.get(name)
            blocked = [dep for dep in stage.deps if rows[dep]["status"] != "passed"]
            if (
                "timeline" in blocked
                and self.records.get("timeline", {}).get("status") == "passed"
                and rows["roughcut"]["status"] == "passed"
                and old
            ):
                # Pending clock edits can be isolated when the consumer's own slice still matches.
                try:
                    if self.snapshot(name, old["extra"]) == old["snapshot"]:
                        blocked.remove("timeline")
                except ERRORS:
                    pass
            if (
                "storyboard" in blocked
                and name.startswith("layout:")
                and old
                and self.records.get("storyboard", {}).get("status") == "passed"
                and rows["timeline"]["status"] == "passed"
            ):
                # A change only to an illustration need not invalidate an identical composition.
                try:
                    if self.snapshot(name, old["extra"]) == old["snapshot"]:
                        blocked.remove("storyboard")
                except ERRORS:
                    pass
            if (
                name == "mix"
                and rows["broll"]["status"] != "passed"
                and not (old and old.get("status") == "passed")
            ):
                blocked.append("broll")
            reason = ""
            if name == "roughcut" and source["status"] != "verified":
                status, reason = "stale" if old else "needs_source", source["reason"]
            elif blocked:
                status = "stale" if old else "blocked"
                reason = "依赖 " + "、".join(blocked)
            elif old and old["status"] == "passed":
                try:
                    now = self.snapshot(name, old["extra"])
                    status = "passed" if now == old["snapshot"] else "stale"
                    if status == "stale":
                        changed = [
                            k
                            for k, v in now["files"].items()
                            if old["snapshot"]["files"].get(k) != v
                        ]
                        reason = "变更 " + ("、".join(changed) or "配置或上游版本")
                except ERRORS as e:
                    status, reason = "stale", str(e)
            elif old:
                status, reason = "stale", old["reason"]
            elif name == "approval":
                status, reason = "awaiting_review", "等待实际审核与确认.json"
            else:
                status = "ready"
            files = list(stage.files)
            if name.startswith("compose:"):
                view = name.split(":")[1]
                try:
                    if load(self.root / view / "版式.json")[view].get("variant") == "b":
                        files.append(view + "/局部.json")
                except ERRORS:
                    pass
            if name == "roughcut":
                files += ["正文.json（fps、frames、edits）", "project.json 指定的原片"]
                if (
                    self.project["profile"] == "master"
                    and self.project["goal"] == "review"
                ):
                    files.append(
                        "剪前用 dialogue-scan source 逐窗听原声，剪后用 dialogue-scan rough 全片复听"
                    )
            if name.startswith("review:") and self.project["profile"] == "master":
                view = name.split(":")[1]
                files += [
                    "全段听审/source/review.json",
                    "全段听审/rough/review.json",
                    f"全段听审/{view}/review.json",
                ]
            if name == "head" and self.style["head"].get("mode") == "lock_zoom":
                files += [
                    "head/record.json",
                    "head/review.json",
                    "head/head.mp4",
                    self.style["head"]["source"],
                ]
            kind = name.split(":")[0]
            guide = (
                "references/" + GUIDES[kind] + ".md"
                if kind in GUIDES
                else "references/19-head-handoff.md"
            )
            if (
                kind in ("layout", "progress")
                and self.style["layouts"].get(name.split(":")[1], {}).get("strategy")
                == "semantic"
            ):
                guide = "references/12-semantic.md"
            rows[name] = {
                "guide": guide,
                "status": status,
                "reason": reason,
                "blocked_by": blocked,
                "requires": files,
            }
        todo = [
            k
            for k, v in rows.items()
            if v["status"] != "passed" and not v["blocked_by"]
        ]
        return {
            "version": self.pin,
            "partners": modules,
            "source": source,
            "profile": self.project["profile"],
            "goal": self.project["goal"],
            "stages": rows,
            "next": todo,
            "complete": not todo,
        }

    def lock_task(self):
        require("storyboard" in self.graph, "当前范围没有分镜")
        require(
            self.status()["stages"]["timeline"]["status"] == "passed",
            "请先登记正文时间表",
        )
        task = load(self.root / "任务.json")
        require(
            task["timeline"]["file"] == "正文.json" and task["segments"],
            "请检查时间表和分镜任务",
        )
        check_timeline(task, self.root)
        if self.project["visual_mode"] != "camera":
            require(
                task.get("edit_mode") == self.project["visual_mode"], "剪法与本片不符"
            )
        with (self.root / "任务.lock").open("x") as lock:
            lock.write(task_version(task))

    def validate_stage(self, name):
        require(name in self.graph, "阶段不存在或超出当前委托范围 " + name)
        rows = self.status()["stages"]
        require(not rows[name]["blocked_by"], rows[name]["reason"])
        if name == "mix":
            require(rows["broll"]["status"] == "passed", "先核实分镜授权和实际音效")
        if name == "timeline":
            require(
                load(self.root / "正文.json").get("timing_basis") != "原稿句级字幕",
                "仅有原稿句级字幕，正式锁时前须实核原声词组与时间",
            )
        if name == "storyboard":
            require(
                (self.root / "任务.lock").is_file(),
                "缺任务.lock，核实任务后运行 workflow.py 工程目录 lock-task",
            )
        extra = inspect(self.root, name, self.project, self.style, self.digest)
        if name.startswith("progress:"):
            person = load(self.root / name.split(":")[1] / "进度条.json")["style"]
            for other, row in rows.items():
                if (
                    other.startswith("progress:")
                    and other != name
                    and row["status"] == "passed"
                ):
                    peer = self.root / other.split(":")[1] / "进度条.json"
                    require(load(peer)["style"] == person, "不同画幅必须使用同一人物")
        return extra, self.snapshot(name, extra)

    def change(self, name, note, reset=False):
        require(name in self.graph, "该阶段未启用 " + name)
        require(
            evidence(note) and not note.startswith("替换成本片"),
            "请记录实际检查依据或返工原因",
        )
        timestamp = datetime.now(timezone.utc).isoformat()
        if not reset:
            from project_review import real_text

            require(real_text(note), "未检查或待补的记录不能登记完成")
            extra, snap = self.validate_stage(name)
            old = self.records.get(name, {})
            if (
                old.get("status") == "passed"
                and old.get("snapshot") == snap
                and old.get("note") == note
            ):
                return
        before = self.status()["stages"]
        affected = {name}
        if reset:
            for key, stage in self.graph.items():
                if affected.intersection(stage.deps):
                    affected.add(key)
        event = {
            "stage": name,
            "time": timestamp,
            "author": getpass.getuser(),
            "note": note,
            "action": "invalidate" if reset else "complete",
            "affected": sorted(affected),
        }
        if not reset:
            event["snapshot"] = snap
        self.state["history"].append(event)
        for key in affected.intersection(self.records) if reset else []:
            self.records[key] = {
                "status": "stale",
                "reason": name + " 重新核对或退回，" + note,
            }
        if reset:
            self.records[name] = {"status": "stale", "reason": note}
        else:
            self.records[name] = {
                "status": "passed",
                "snapshot": snap,
                "extra": extra,
                "note": note,
                "time": timestamp,
                "revision": len(self.state["history"]),
            }
        if not reset:
            after = self.status()["stages"]
            event["affected"] = sorted(
                {name} | {k for k in after if after[k]["status"] != before[k]["status"]}
            )
        save(self.root / "state.json", self.state)
