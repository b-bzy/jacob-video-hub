"""Test an authored single illustration against one verified dialogue. No layout, approval or final binding."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from check_plan import ERRORS, require
from dialogue_trial import steps_for, verify, video_packets
from review_inputs import check_timeline
from shadow import launch, sha
from speech_timing import align, illustration
from workflow_dependencies import BASE, fingerprint, lock, timeline_slice
from workflow_pilot import check_shot, module, preview
from workflow_project import initialize, load, save
from workflow_rehearsal import compare_pilot
from workflow_state import Workflow


def plan_for(recipe, path):
    plan = load(path)
    if "story" not in plan:
        require(
            plan.get("use_recipe_story") is True and "story" in recipe,
            "缺本镜的逐拍草图或原配方引用",
        )
        plan = plan | {"story": recipe["story"]}
    return plan


def task_for(recipe, body, plan, clock):
    require(
        plan["case"] == recipe["case"]
        and plan["source"] == recipe["source_sha256"]
        and plan["status"] == "reference-only",
        "草图来源或试做范围不符",
    )
    _, _, mapped, frame = align(recipe, body)
    shot, proposal = illustration(
        recipe | {"story": plan["story"]}, body, mapped, frame, plan["stop_word"]
    )
    require(
        body["words"] == clock["words"]
        and body["edits"] == clock["edits"]
        and body["frames"] == clock["frames"]
        and body["fps"] == clock["fps"],
        "分镜没有使用本版正文",
    )
    return shot, proposal


def slice_voice(shot, source, voice):
    start = shot["start"] * 1600
    stop = start + shot["frames"] * 1600
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-i",
            source,
            "-af",
            f"atrim=start_sample={start}:end_sample={stop},asetpts=PTS-STARTPTS",
            "-c:a",
            "pcm_s24le",
            voice,
        ],
        check=True,
    )


def draft_for(project, recipe, clock, proposed):
    draft = {
        "source": recipe["source_sha256"],
        "segments": [proposed["task"]],
        "timeline": {
            "file": "正文.json",
            "scope": "speech-v1",
            "sha256": fingerprint(timeline_slice(clock)),
        },
        "window": [0, clock["frames"] / 30],
    }
    check_timeline(draft, project)
    return {
        "task": draft,
        "row": proposed["row"],
        "approval": False,
        "sketch": "独立/runs 下本次 still.png，见单镜记录",
    }


def action_list(raw, proposed, shot, proposal):
    indices = proposed["task"]["word_indices"]
    return [
        {
            "body_frame": shot["start"] + item["frame"],
            "spoken_frame": shot["start"] + item["spoken"],
            "source_index": raw["source_word_indices"][idx],
            "body_index": idx,
            "word": item["word"],
            "action": action,
        }
        for idx, item, action in zip(
            indices, shot["beats"], proposal["actions"], strict=True
        )
    ]


def sound_for(shot, voice, standalone):
    return {
        "schema": 1,
        "mode": "mix",
        "source": str(voice),
        "track": 0,
        "fps": "30",
        "frames": shot["frames"],
        "events": [
            {"file": str(standalone / k), "start": 0, "gain_db": -3}
            for k in ("keys.wav", "paper.wav")
        ],
    }


def review_for(shot, demo):
    return {
        "schema": 1,
        "fps": "30",
        "frames": shot["frames"],
        "cover": 0,
        "media": str(demo),
        "size": shot["size"],
        "expected_sha": sha(demo),
        "check_frames": sorted(
            {
                n
                for beat in shot["beats"]
                for n in [beat["frame"] - 1, beat["frame"]]
                if n >= 0
            }
        ),
    }


def pilot(source, speech, plan_path, font, out):
    source, speech, font, out = [p.resolve() for p in (source, speech, font, out)]
    existing = verify(speech, source)
    recipe = load(speech / "case.json")
    sides = plan_for(recipe, plan_path)
    clock = load(speech / "正文.json")
    home = speech / "runs"

    def prior(key):
        return home / existing["runs"][key] / "output"

    raw = load(prior("roughcut") / "result.json")
    shot, proposal = task_for(recipe, raw, sides, clock)
    out.mkdir(parents=True, exist_ok=False)
    save(out / "plan.json", sides)
    save(out / "shot.json", shot)
    pin = lock()
    records = {}

    def step(key, target, x):
        req = out / (key + ".json")
        save(req, x)
        rec = launch(target, req, out)
        records[key] = rec["run"]
        result = load(out / "runs" / rec["run"] / "output/result.json")
        require(
            rec["status"] != "blocked",
            key + " 退回 " + str(result.get("issues", result)),
        )
        return result

    proposed = step("story", "storyboard", proposal)
    require(proposed["status"] == "needs_review", "分镜不得自行确认")
    project = out / "待核工程"
    initialize(
        project,
        SimpleNamespace(
            source=source,
            fps=clock["fps"],
            canvas=["horizontal"],
            name=recipe["case"],
            profile="preview",
            goal="review",
            editing_mode="standard",
            visual_mode="screen_plus",
            style=None,
        ),
    )
    save(project / "正文.json", clock)
    save(out / "分镜待审.json", draft_for(project, recipe, clock, proposed))
    voice = out / "本镜人声.wav"
    slice_voice(shot, prior("voice") / "人声.wav", voice)
    cli = BASE / "modules/jacob-broll/scripts/run.py"
    store = out / "独立"
    independent = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                cli,
                "run",
                out / "shot.json",
                store,
                "--font",
                font,
                "--dialogue",
                voice,
            ]
        )
    )
    runner = module()
    standalone = runner.folder_for(store, independent["run"])
    receipt = preview(
        Workflow(project),
        SimpleNamespace(input=out / "shot.json", font=font, dialogue=voice),
    )
    nested = runner.folder_for(project / "pilot", receipt["run"])
    rec = runner.history(project / "pilot", receipt["run"])
    evidence = compare_pilot(standalone, nested)
    row = proposed["row"] | {
        "pilot": {k: v for k, v in receipt.items() if k not in ("status", "run")}
    }
    check_shot(row, rec, shot, clock["fps"], proposed["task"]["anchors"])
    actions = action_list(raw, proposed, shot, proposal)
    mix = step("sound", "audio", sound_for(shot, voice, standalone))
    demo = out / "图解试听.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-i",
            standalone / "preview.mp4",
            "-i",
            out / "runs" / records["sound"] / "output/混音.wav",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-map_chapters",
            "-1",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-movflags",
            "+faststart",
            demo,
        ],
        check=True,
    )
    checked = step("review", "cut-review", review_for(shot, demo))
    require(
        lock() == pin
        and not Workflow(project).records
        and not (project / "确认.json").exists(),
        "运行期间版本改变或产生意外登记",
    )
    proof = {
        "case": recipe["case"],
        "lock": pin,
        "scope": "single-shot",
        "status": "awaiting_review",
        "approval": False,
        "golden": False,
        "runs": records,
        "source": recipe["source_sha256"],
        "dialogue": sha(voice),
        "speech_record": sha(speech / "试听记录.json"),
        "plan": sha(out / "plan.json"),
        "standalone": standalone.name,
        "pilot": nested.name,
        "comparison": evidence,
        "selection": rec["case_selection"],
        "actions": actions,
        "span": [shot["start"], shot["start"] + shot["frames"]],
        "media": sha(demo),
        "mix": [mix["lufs"], mix["true_peak"]],
        "encoded": [checked["lufs"], checked["true_peak_dbtp"]],
    }
    save(out / "单镜记录.json", proof)
    return verify_pilot(source, speech, plan_path, font, out)


def verify_pilot(source, speech, plan_path, font, out):
    source, speech, font, out = [p.resolve() for p in (source, speech, font, out)]
    rec = load(out / "单镜记录.json")
    require(
        rec["approval"] is False
        and rec["golden"] is False
        and rec["scope"] == "single-shot"
        and rec["status"] == "awaiting_review",
        "单镜试做不可授权或转为标准",
    )
    existing = verify(speech, source)
    recipe = load(speech / "case.json")
    plan = plan_for(recipe, plan_path)
    require(
        rec["speech_record"] == sha(speech / "试听记录.json")
        and rec["source"] == existing["source"]
        and rec["case"] == existing["case"]
        and rec["lock"] == existing["lock"]
        and rec["plan"] == sha(out / "plan.json")
        and plan == load(out / "plan.json"),
        "单镜与口播、原片、计划或版本不匹配",
    )
    prior = speech / "runs"
    body = load(prior / existing["runs"]["roughcut"] / "output/result.json")
    clock = load(speech / "正文.json")
    shot, proposal = task_for(recipe, body, plan, clock)
    project = out / "待核工程"
    flow = Workflow(project)
    require(
        flow.pin == rec["lock"]
        and not flow.records
        and not (project / "确认.json").exists()
        and load(project / "正文.json") == clock,
        "试做工程有登记、确认或正文变化",
    )
    _, req, res, inputs = steps_for(
        out,
        rec["runs"],
        {"story": "storyboard", "sound": "audio", "review": "cut-review"},
        rec["lock"],
    )
    story = res["story"]
    require(
        shot == load(out / "shot.json")
        and req["story"] == proposal
        and load(out / "分镜待审.json") == draft_for(project, recipe, clock, story)
        and rec["actions"] == action_list(body, story, shot, proposal)
        and rec["span"] == [shot["start"], shot["start"] + shot["frames"]],
        "单镜原话、动作、区间或待审稿发生变化",
    )
    voice = out / "本镜人声.wav"
    with tempfile.TemporaryDirectory() as td:
        copy = Path(td) / "check.wav"
        slice_voice(shot, prior / existing["runs"]["voice"] / "output/人声.wav", copy)
        require(
            sha(copy) == sha(voice) == rec["dialogue"], "本镜人声和本版入出点不对应"
        )
    runner = module()
    paths = {}
    for name, store in [("standalone", out / "独立"), ("pilot", project / "pilot")]:
        item = runner.history(store, rec[name])
        paths[name] = runner.folder_for(store, rec[name])
        origin = (
            "standalone"
            if name == "standalone"
            else {"scope": "preview", "project": recipe["case"], "lock": rec["lock"]}
        )
        require(
            item["origin"] == origin
            and item["id"] == rec[name]
            and item["input"] == fingerprint(shot)
            and item["objects"] == {"font": sha(font), "dialogue": rec["dialogue"]}
            and item["case_selection"] == rec["selection"],
            "单镜身份、样片选择、资源或来源变化 " + name,
        )
    output = item["outputs"]
    row = story["row"] | {
        "pilot": {
            "input": item["input"],
            "overlay": output["overlay.mov"],
            "sample": output["preview.mp4"],
            "paper": output["paper.wav"],
            "keys": output["keys.wav"],
        }
    }
    check_shot(row, item, shot, clock["fps"], story["task"]["anchors"])
    standalone = paths["standalone"]
    require(
        rec["comparison"] == compare_pilot(standalone, paths["pilot"]),
        "独立和总控调用结果对照不符",
    )
    demo = out / "图解试听.mp4"
    mix, review = res["sound"], res["review"]
    expected_mix = sound_for(shot, voice, standalone)
    original = req["sound"]
    require(
        original
        == expected_mix | {"source": original["source"], "events": original["events"]}
        and len(original["events"]) == 2
        and all(
            a == b | {"file": a["file"]}
            for a, b in zip(original["events"], expected_mix["events"], strict=True)
        )
        and mix["events"] == original["events"]
        and inputs["sound"]
        == {
            "source": sha(voice),
            **{
                a["file"]: sha(b["file"])
                for a, b in zip(original["events"], expected_mix["events"], strict=True)
            },
        }
        and rec["mix"] == [mix["lufs"], mix["true_peak"]],
        "人声、键音或纸声的事件或实测变化",
    )
    require(
        sha(demo) == rec["media"] == review["sha256"] == inputs["review"]["media"]
        and req["review"] == review_for(shot, demo) | {"media": req["review"]["media"]}
        and video_packets(demo) == video_packets(standalone / "preview.mp4")
        and rec["encoded"] == [review["lufs"], review["true_peak_dbtp"]],
        "单镜试听或复核不对应当前版本",
    )
    return rec


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "speech", "plan", "font", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        result = (verify_pilot if args.verify else pilot)(
            args.source, args.speech, args.plan, args.font, args.output
        )
        print(
            json.dumps(
                {
                    k: result[k]
                    for k in ("case", "span", "encoded", "approval", "status")
                },
                ensure_ascii=False,
            )
        )
    except (*ERRORS, StopIteration) as exc:
        parser.exit(2, "退回 " + str(exc) + "\n")
