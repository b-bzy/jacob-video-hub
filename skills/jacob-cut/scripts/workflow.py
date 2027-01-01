#!/usr/bin/env python3
"""Jacob-cut P0.5 查看待办、检查交接产物和退回受影响的步骤。"""

import argparse
import os
import fcntl
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from check_plan import ERRORS
from layout_plan import MASTER_CANVASES
from workflow_checks import dialogue_input
from workflow_project import GOALS, initialize, load
from workflow_state import Workflow

QUALITY_ERRORS = ERRORS + (subprocess.TimeoutExpired,)


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="本期剪辑工程目录")
    commands = parser.add_subparsers(dest="cmd", required=True)
    # Use the same implementation in Cut and the separately callable B-roll module.
    batch = commands.add_parser("handwriting-all", help="跨分镜扫描、批量渲染与合成手写字板")
    batch.add_argument("options", nargs=argparse.REMAINDER)
    cover = commands.add_parser("pipeline-cover", help="按本期配置补齐四画幅封面，已有同版就校验")
    cover.add_argument("--workspace", type=Path, default=Path(os.getenv("JACOB_CONTENT_ROOT") or Path.cwd()).expanduser())
    cover.add_argument("--covers", type=Path, required=True)
    cover.add_argument("--screening",action="store_true",help="只用项目工作标题生成试排")
    final = commands.add_parser("pipeline-check", help="检查原话、三版成片、四种封面、首帧和发布材料")
    final.add_argument("--screening", action="store_true", help="只核本地审看文件，不授予定稿")
    final.add_argument("--manifest",type=Path,help="本地制作.json 的位置")
    commands.add_parser("screen-scan", help="只读查找录屏低音量时的画面变化，待人工确认")
    screen = commands.add_parser("screen-check", help="按本期录屏保护记录验证操作和局部遮挡")
    screen.add_argument("--filter", action="store_true", help="仅生成用于无损底片的遮挡滤镜，不核验成片")
    new = commands.add_parser("init", help="创建本期工程，不覆盖已有内容")
    new.add_argument("--source", required=True, type=Path)
    new.add_argument("--name")
    new.add_argument("--fps", required=True, help="正文帧率，如 30 或 30000/1001")
    new.add_argument(
        "--canvas", action="append", choices=MASTER_CANVASES, help="可重复，默认全部"
    )
    new.add_argument("--profile", choices=("master", "preview"), default="master")
    new.add_argument("--goal", choices=GOALS, default="review")
    new.add_argument(
        "--visual-mode",
        required=True,
        choices=("screen_plus", "board_rebuild", "camera"),
    )
    new.add_argument(
        "--editing-mode",
        choices=("standard", "conservative", "dense"),
        default="standard",
    )
    new.add_argument("--style", type=Path, help="复制风格配置快照")
    voice = commands.add_parser(
        "stage-dialogue", help="核对选段，导入待听审的独立口播工程"
    )
    voice.add_argument("--voice", type=Path, required=True)
    voice.add_argument("--source", type=Path, required=True)
    voice.add_argument("--engine", type=Path, help="可指定旧试剪的干净检出目录")
    voice.add_argument("--srt", type=Path, help="另选一份经过校词的显示字幕")
    voice.add_argument(
        "--visual-mode",
        choices=("screen_plus", "board_rebuild", "camera"),
        required=True,
    )
    voice.add_argument("--goal", choices=GOALS, default="subtitle")
    voice.add_argument("--canvas", action="append", choices=MASTER_CANVASES)
    commands.add_parser(
        "source-pauses", help="在原片音轨逐处核对低电平、原词和剪口，只读"
    )
    cards = commands.add_parser(
        "text-cards", help="按已审分镜生成各画幅手写文字板和轻键声"
    )
    cards.add_argument("--fonts", type=Path, help="Excalidraw 字体根目录")
    cards.add_argument(
        "--mix", action="store_true", help="从人声混入各镜键声，保留已有混音"
    )
    cards.add_argument("--events", type=Path, help="混音时再加入的其他音效事件数组")
    finish = commands.add_parser(
        "dialogue-finish", help="核实逐窗听审。有精确的已听残留时从原片自动重剪到新目录"
    )
    finish.add_argument("stage", choices=["source", "rough", "final"])
    finish.add_argument("--canvas", choices=list(MASTER_CANVASES))
    scan = commands.add_parser(
        "dialogue-scan", help="为原声、粗剪或各版实片生成全段听审窗口与待填表"
    )
    scan.add_argument("stage", choices=["source", "rough", "final"])
    scan.add_argument("--canvas", choices=[*MASTER_CANVASES, "all"], default="all")
    scan.add_argument(
        "--offset", type=float, default=0, help="原片词表相对原片的时间偏移，秒"
    )
    scan.add_argument(
        "--index-only", action="store_true", help="仅生成索引和表，在原媒体逐窗播放"
    )
    scan.add_argument(
        "--rescan", action="store_true", help="重新扫描，成功后将旧记录归档"
    )
    commands.add_parser(
        "dialogue-status", help="复测原始导入版的逐刀声画和字幕，不签收"
    )
    trial = commands.add_parser(
        "stage-trial", help="从单镜技术试剪另建待核工程，保留原件"
    )
    for flag in ("render", "proof", "source", "font"):
        trial.add_argument("--" + flag, type=Path, required=True)
    commands.add_parser("trial-status", help="重新核对导入时的试剪文件和单镜，不登记")
    layout = commands.add_parser(
        "layout", help="从语义分镜生成各画幅版式，不签收、不覆盖"
    )
    layout.add_argument("--canvas", choices=[*MASTER_CANVASES, "all"], default="all")
    commands.add_parser("lock-task", help="锁定已复核的任务.json，不覆盖现有任务锁")
    commands.add_parser(
        "approval-request", help="查看本期分镜审核的范围与版本，不写确认"
    )
    sample = commands.add_parser("pilot", help="独立试做一个镜头，不登记审批或交付")
    sample.add_argument("input", type=Path)
    sample.add_argument("--font", type=Path, required=True)
    sample.add_argument("--dialogue", type=Path)
    commands.add_parser("bind", help="按批准的分镜接入已核验样片").add_argument("run")
    commands.add_parser("impact", help="预演候选文件变更，不修改工程").add_argument(
        "proposal", type=Path
    )
    commands.add_parser("snapshot", help="保存独立工程快照").add_argument(
        "--note", required=True
    )
    commands.add_parser("link-source", help="只将本机路径指向同版原片").add_argument(
        "source", type=Path
    )
    history = commands.add_parser("diff", help="比较两次快照")
    history.add_argument("a")
    history.add_argument("b")
    restore = commands.add_parser("restore", help="在新目录恢复历史快照")
    restore.add_argument("id")
    restore.add_argument(
        "--source", type=Path, help="原片已迁移时，指定内容相同的本机原片"
    )
    restore.add_argument("target", type=Path)
    restore.add_argument("--screen-reference", type=Path, help="明确同意在恢复目录复制本期已核准的未遮挡参照")
    restore.add_argument(
        "--include-trial-pilot",
        action="store_true",
        help="同时恢复试剪导入时那一个单镜",
    )
    quality = commands.add_parser(
        "quality", help="只读检查显示区域，按需调用 Jacob-enhance"
    )
    quality.add_argument("--input", type=Path, help="可选的本期录屏区域与实看观察 JSON")
    handoff = commands.add_parser(
        "handoff", help="只读核对本期封面与本地交付，绝不发布"
    )
    handoff.add_argument(
        "--work", required=True, type=Path, help="Publish 的本期作品根目录"
    )
    handoff.add_argument("--covers", type=Path, help="本期四张正式封面所在目录")
    handoff.add_argument(
        "--approved-vertical-sha256", help="独立 PNG 交接时提供已单独确认的本期 9:16 专图摘要"
    )
    handoff.add_argument("--title", help="封面定稿标题原文，保留换行")
    status = commands.add_parser("status", help="复算依赖、变更和待办")
    status.add_argument("--json", action="store_true")
    for key, label in [
        ("check", "只检查，不签收"),
        ("complete", "检查后登记本阶段"),
        ("invalidate", "退回本阶段和下游，保留文件"),
    ]:
        sub = commands.add_parser(key, help=label)
        sub.add_argument("stage")
        if key != "check":
            sub.add_argument("--note", required=True, help="实际复核依据或退回理由")
    return parser.parse_args()


def scan_dialogue(flow, args):
    from dialogue_review import scan_media

    if args.stage in ("source", "rough"):
        if args.stage == "rough" and args.offset:
            raise ValueError("粗剪使用正文零点")
        if args.canvas != "all":
            raise ValueError("原片听审共用，勿指定画幅")
        keys = [args.stage]
    else:
        if args.offset:
            raise ValueError("审看片使用正文零点，不能指定原片偏移")
        keys = flow.project["canvases"] if args.canvas == "all" else [args.canvas]
    for key in keys:
        media, folder, stage, track, words = dialogue_input(
            flow.root, flow.project, flow.digest, key
        )
        if folder.exists() and not args.rescan:
            index = load(folder / "index.json")
            expected = {
                "stage": stage,
                "track": track,
                "offset": args.offset,
                "media_sha256": flow.digest(media),
                "words_sha256": flow.digest(words) if words else None,
            }
            if any(index.get(k) != v for k, v in expected.items()):
                raise ValueError(f"{key} 的媒体、音轨或词表已变化，核实后加 --rescan")
            print(f"保留已有听审 {folder}，版本变化时加 --rescan")
            continue
        folder.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
            target = Path(tmp) / key
            index = scan_media(
                media,
                target,
                stage,
                track,
                words=words,
                offset=args.offset,
                index_only=args.index_only,
            )
            archive = None
            if folder.exists():
                archive = folder.parent / "归档" / f"{key}-{uuid4().hex}"
                if archive.parent.is_symlink() or not folder.is_dir():
                    raise ValueError("听审和归档路径须为工程内的真实目录")
                archive.parent.mkdir(exist_ok=True)
                folder.rename(archive)
            try:
                target.rename(folder)
            except OSError:
                if archive is not None:
                    archive.rename(folder)
                raise
        print(
            f"{key} 共 {len(index['windows'])} 窗，请逐窗复听后填写 {folder}/review.json"
        )


def check_project_version(root):
    """Standalone reports still work without a project. Locked projects must use their own engine."""
    markers = ("project.json", "versions.lock", "pipeline-v2.json")
    if not any(os.path.lexists(root / name) for name in markers):
        return
    if os.path.lexists(root / "pipeline-v2.json"):
        raise ValueError("请在 V2 入口按工程版本锁恢复")
    for name in ("project.json", "versions.lock"):
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("请先核实本期工程描述与版本锁")
    Workflow(root)


def main():
    if len(sys.argv) >= 3 and sys.argv[2] == "handwriting-all":
        check_project_version(Path(sys.argv[1]).resolve())
        # No project initialization or mutation, so locked legacy exports can also be inspected.
        runner = Path(__file__).resolve().parents[1] / "modules/jacob-broll/scripts/run.py"
        code = subprocess.run([sys.executable, "-B", runner, "handwriting-all",
                               sys.argv[1], *sys.argv[3:]], check=False).returncode
        raise SystemExit(code)
    args = cli()
    root = args.project.resolve()
    if args.cmd in ("pipeline-cover", "pipeline-check"):
        check_project_version(root)
    if args.cmd == "pipeline-cover":
        from production_check import prepare_cover
        print(json.dumps(prepare_cover(root, args.workspace, args.covers, args.screening),ensure_ascii=False,indent=2))
        return
    if args.cmd == "pipeline-check":
        from production_check import review
        summary=review(args.manifest or (root/"本地制作.json"),strict=not args.screening)
        print(json.dumps(summary,ensure_ascii=False,indent=2))
        return
    if args.cmd == "stage-dialogue":
        from dialogue_import import stage

        print(json.dumps(stage(args.project, args), ensure_ascii=False, indent=2))
        return
    if args.cmd == "stage-trial":
        from workflow_rehearsal import stage_trial

        print(json.dumps(stage_trial(args.project, args), ensure_ascii=False, indent=2))
        return
    if args.cmd == "init":
        initialize(root, args)
        print("已初始化", root)
    with (root / "project.json").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.cmd in ("snapshot", "diff", "restore"):
            from project_history import checkpoint, compare, restore

            if args.cmd == "restore":
                result = restore(
                    root, args.id, args.target, args.include_trial_pilot, args.source,
                    screen_reference=args.screen_reference,
                )
            elif args.cmd == "diff":
                result = compare(Workflow(root), args.a, args.b)
            else:
                result = checkpoint(Workflow(root), args.note)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        flow = Workflow(root)
        if args.cmd in ("screen-check", "screen-scan"):
            from screen_guard import scan, validate

            if args.cmd == "screen-scan":
                result = scan(flow.source(), flow.project["audio_track"])
            else:
                from fractions import Fraction
                from workflow_checks import check_source_edits, media

                clock = load(root / "正文.json")
                check_source_edits(root, flow.project, flow.digest, clock)
                result = validate(root, clock, flow.digest, filters_only=args.filter)
                if args.filter:
                    print(result)
                    return
                movie = root / "底片.mp4"
                result["clock_verified_against_movie"] = False
                if movie.exists():
                    media(movie, Fraction(str(clock["fps"])), clock["frames"], audio=False)
                    result["clock_verified_against_movie"] = True
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        if args.cmd == "text-cards":
            from text_cards import generate, mix_cards

            if args.events and not args.mix:
                raise ValueError("--events 需与 --mix 一起使用")
            panels = generate(flow, args.fonts)
            output = mix_cards(flow, panels, args.events) if args.mix else panels
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return
        if args.cmd == "dialogue-finish":
            from dialogue_repair import finish

            print(finish(flow, args.stage, args.canvas))
            return
        if args.cmd == "dialogue-scan":
            scan_dialogue(flow, args)
            return
        if args.cmd == "handoff":
            from delivery_handoff import plan

            result = plan(flow, args.work, args.covers, args.title,
                          approved_vertical_sha256=args.approved_vertical_sha256)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if result["missing"]:
                raise ValueError("完整制作材料未齐，补齐封面、标题和已复核母版后再交接")
            return
        if args.cmd == "source-pauses":
            from source_pauses import project

            print(json.dumps(project(root), ensure_ascii=False, indent=2))
            return
        if args.cmd == "dialogue-status":
            from dialogue_import import dialogue_status

            print(json.dumps(dialogue_status(flow), ensure_ascii=False, indent=2))
            return
        if args.cmd == "link-source":
            from project_source import link

            print(json.dumps(link(flow, args.source), ensure_ascii=False, indent=2))
            return
        if args.cmd == "trial-status":
            from workflow_rehearsal import trial_status

            print(json.dumps(trial_status(flow), ensure_ascii=False, indent=2))
            return
        if args.cmd in ("pilot", "bind", "impact"):
            from workflow_pilot import bind, impact, preview

            result = (
                preview(flow, args)
                if args.cmd == "pilot"
                else (
                    bind(flow, args.run)
                    if args.cmd == "bind"
                    else impact(flow, args.proposal.resolve())
                )
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        if args.cmd == "approval-request":
            from project_approval import request

            print(json.dumps(request(flow), ensure_ascii=False, indent=2))
            return
        if args.cmd == "layout":
            from semantic_bridge import generate

            generate(flow, args.canvas)
            return
        if args.cmd == "lock-task":
            flow.lock_task()
            print("已生成任务.lock，仍须审查分镜版本")
            return
        if args.cmd == "check":
            flow.validate_stage(args.stage)
            print(args.stage, "交接检查通过，未登记完工")
            return
        if args.cmd in ("complete", "invalidate"):
            flow.change(args.stage, args.note, args.cmd == "invalidate")
        result = flow.status()
        if (
            args.cmd == "quality"
            or (args.cmd == "status" and not result["complete"])
            or (args.cmd == "complete" and args.stage.startswith("layout:"))
        ):
            from quality_route import route

            try:
                quality = route(flow, result, getattr(args, "input", None))
            except QUALITY_ERRORS as exc:
                if args.cmd == "quality":
                    raise ValueError("画质分流失败 " + str(exc)) from exc
                quality = {
                    "invoked": None,
                    "rendered": False,
                    "items": [],
                    "error": str(exc),
                }
            if args.cmd == "quality":
                print(json.dumps(quality, ensure_ascii=False, indent=2))
                return
            result["quality"] = quality
        if getattr(args, "json", False):
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        print("委托范围", result["goal"], "画布", result["profile"])
        quality = result.get("quality", {})
        if quality.get("error"):
            print("画质待核，原素材保留", quality["error"])
        elif quality.get("invoked"):
            print("Jacob-enhance 仅提供建议，未改动素材。用 quality 查看逐区域结果。")
        for module in result.get("partners", {}).values():
            if not module["available"]:
                print(module["reason"])
        for name, row in result["stages"].items():
            print(f"{name:24} {row['status']:16} {row['reason']}")
        if result["complete"]:
            print(
                "当前范围已登记完成", result["goal"], "。仅代表剪辑范围。完整制作须另跑 pipeline-check 并核实封面和交付文件，未执行发布。"
            )
        else:
            print("可处理", "、".join(result["next"]))
            first = result["next"][0]
            print("操作依据", result["stages"][first]["guide"])
            print(
                "下一步",
                first,
                "所需产物",
                " ".join(result["stages"][first]["requires"]) or "已确认分镜中的素材",
            )


if __name__ == "__main__":
    try:
        main()
    except ERRORS as exc:
        print("退回", exc, file=sys.stderr)
        sys.exit(2)
