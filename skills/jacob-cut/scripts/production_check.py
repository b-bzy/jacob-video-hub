"""Verify a production handoff against the source, timed narrative, covers and encoded first frames."""
from pathlib import Path
from fractions import Fraction
import json
import subprocess
import hashlib
import math
from PIL import Image, ImageChops, ImageStat

VIEWS = {"horizontal":"16x9","vertical":"9x16","xiaohongshu":"3x4"}
SIZES = {"16x9":(1280,720),"9x16":(1080,1920),"3x4":(960,1280),"4x3":(1280,960)}
CORE = ("background","problem","cause","method","result","demo")


def need(ok,reason):
    if not ok:
        raise ValueError(reason)


def sha(file):
    with Path(file).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def load(file):
    return json.loads(Path(file).read_text(encoding="utf-8"))


def evidence(value):
    return isinstance(value,str) and len(value.strip()) >= 4 and value.strip().lower() not in ("待确认","待填写","略过","todo","pending","test")


def content(plan, clock):
    """Check protected spans against actual edits, not only a pre-trimmed transcript."""
    need(plan.get("kind") in ("explainer","custom"),"缺内容类型和保留范围")
    required = CORE if plan["kind"]=="explainer" else plan.get("required")
    need(required and all(isinstance(k,str) and k for k in required),"没有内容锚点")
    fps = Fraction(str(clock["fps"]))
    need(fps>0 and type(clock["frames"]) is int and clock["frames"]>0,"正文时钟无效")
    edits = clock["edits"]
    source_order=sorted(edits,key=lambda e:e["in"])
    need(all(a["out"]<=b["in"] for a,b in zip(source_order,source_order[1:])),"原声区间重复，案例前移时不要重复原话")
    end=0
    for edit in edits:
        a,b=edit["body_frames"]
        need(a==end<b and edit["speed"]>0 and edit["out"]>edit["in"]>=0 and
             abs((edit["out"]-edit["in"])*float(fps)/edit["speed"]-(b-a))<=1,
             "正文出现断档或变速后未重排")
        end=b
    need(end==clock["frames"],"正文结束位置不对")
    anchors=plan.get("anchors",[])
    marks={}; seen=set()
    for anchor in anchors:
        k=anchor["role"]
        a,b=anchor["source"]
        need(all(type(n) in (int,float) and math.isfinite(n) for n in [a,b]) and 0<=a<b and isinstance(anchor.get("quote"),str) and anchor["quote"].strip() and evidence(anchor.get("visual")),f"{k} 需要原话、画面依据及原片秒数")
        need((a,b) not in seen,"同一段原话不能代填不同的保留项")
        seen.add((a,b))
        selected=[e for e in edits if e["in"]<=a<b<=e["out"]]
        need(len(selected)==1,f"{k} 原片 {a}–{b} 秒被删或切断。恢复原声或拆成真实的连续短句分别核对")
        item=selected[0]
        t0=item["body_frames"][0]+round((a-item["in"])*float(fps)/item["speed"])
        t1=item["body_frames"][0]+round((b-item["in"])*float(fps)/item["speed"])
        need(t1>t0, f"{k} 在新时钟上不足一帧")
        spoken="".join(w for x,y,w in clock["words"] if x*float(fps)<t1 and y*float(fps)>t0)
        import re
        normalize=lambda s:re.sub(r"[^\w]","",s.casefold())
        need(normalize(anchor["quote"]) and normalize(anchor["quote"]) in normalize(spoken), f"{k} 与保留原话不符")
        marks.setdefault(k,[]).append([t0,t1])
    for k in required:
        need(marks.get(k) or evidence(plan.get("absent",{}).get(k)),f"内容缺项 {k}。原片未涉及时写明原因")
    if plan.get("frontload") is not None:
        rule=plan["frontload"]
        need(marks.get("demo") and min(marks["demo"])[0]<=float(fps)*rule["by_second"]
             and evidence(rule.get("transition")), "实际示范未前置或未交代如何回到背景")
    return marks


def check_art(folder,source_sha,title,strict):
    folder=Path(folder)
    config=load(folder/"config.json")
    need(config["video_sha256"]==source_sha and sha(config["video"])==source_sha,"封面不是本期原片")
    need(title and title=="".join(config["title"])==config["title_raw"],"标题与本期封面不一致")
    draft = config.get("title_source")=="project" and config.get("draft") is True
    need((draft and not strict) or (config.get("title_source")=="author" and not config.get("draft")),"当前为工作标题，只可出审看包")
    receipt=load(folder/("封面试排核对.json" if draft else "封面验收.json"))
    need(receipt.get("config_sha256")==sha(folder/"config.json") and receipt.get("video_sha256")==source_sha
         and receipt.get("style")==config["style"] and receipt.get("title_raw")==title,"封面配置或素材已变化，请重新渲染")
    paths={}
    for ratio,sz in SIZES.items():
        f=folder/f"正式封面_{ratio}.png"
        need(f.is_file() and not f.is_symlink() and sha(f)==receipt["outputs"].get(f.name),f"漏做或换错 {ratio} 封面")
        with Image.open(f) as im:
            need(im.format=="PNG" and im.size==sz, f"封面尺寸不对 {ratio}")
            im.verify()
        paths[ratio]=f
    return paths,draft


def prepare_cover(root, workspace, folder, screening=False):
    """Use the project Cover contract. Never publish or infer an author decision."""
    import sys
    contract = Path(__file__).resolve().parents[2] / "jacob-video-production/scripts/cover_contract.py"
    need(contract.is_file(), "找不到同一 Hub 的 Jacob Cover 生成入口")
    folder = folder.resolve(strict=True)
    cfg=load(folder/"config.json")
    metadata=load(root/"project.json") if (root/"project.json").exists() else load(root/"本地制作.json")
    source=(root/metadata["source"]).resolve(strict=True)
    identity=sha(source)
    need(identity==metadata["source_sha256"]==cfg["video_sha256"] and sha(cfg["video"])==identity,
         "封面配置与当前工程原片不同")
    if metadata.get("title"):
        need(metadata["title"]==cfg["title_raw"],"本期工作标题与图上标题不同")
    receipt=folder/("封面试排核对.json" if screening else "封面验收.json")
    prefix="draft-" if screening else ""
    made=False
    if not receipt.exists():
        subprocess.run([sys.executable,"-B",contract,prefix+"render",folder],check=True,stdout=subprocess.PIPE)
        made=True
    subprocess.run([sys.executable,"-B",contract,prefix+"verify",folder],check=True,stdout=subprocess.PIPE)
    paths,draft=check_art(folder,identity,cfg["title_raw"],not screening)
    return dict(rendered=made,draft=draft,files={k:str(v) for k,v in paths.items()},approval=False)


def first_frames(movie,cover):
    # Compare the overall image and each tile. The next frame must return to the body.
    with Image.open(cover) as im:
        w,h=im.size
        target=im.convert("RGB").resize((w//2,h//2),Image.Resampling.LANCZOS)
    x,y=target.size
    raw=subprocess.check_output(["ffmpeg","-v","error","-nostdin","-i",movie,"-an","-frames:v","2","-vf",f"scale={x}:{y}:flags=area","-pix_fmt","rgb24","-f","rawvideo","-"])
    unit=x*y*3
    need(len(raw)==unit*2,"读不到连续两帧")
    def errors(n):
        im=Image.frombytes("RGB",(x,y),raw[n*unit:(n+1)*unit])
        delta=ImageChops.difference(target,im)
        mean=lambda region:sum(ImageStat.Stat(region).mean)/3
        return round(mean(delta),3),max(mean(delta.crop((a*x//4,b*y//4,(a+1)*x//4,(b+1)*y//4))) for a in range(4) for b in range(4))
    first,tile=errors(0);second,_=errors(1)
    need(first<=10 and tile<=22, f"{movie.name} 首帧与本期封面不一致")
    need(second>first+2, f"{movie.name} 第 2 帧仍是封面，检查插帧数量")
    return dict(first_mae=first,second_mae=second)


def review(manifest, *, strict=False):
    spec=load(manifest)
    home=Path(manifest).resolve().parent
    file=lambda s:home/s
    clock=load(file(spec["clock"]))
    need(sha(file(spec["clock"]))==spec["clock_sha256"],"时间轴改变，先复核内容和声音")
    source_sha=sha(file(spec["source"]))
    need(spec["source_sha256"]==source_sha,"原片已变化")
    need(all(Path(e["source"]).name==file(spec["source"]).name for e in clock["edits"]),"剪辑表混入其他原片")
    need(sha(file(spec["content"])) == spec["content_sha256"], "保留项改变，需要重新对照原始约定")
    protected=content(load(file(spec["content"])),clock)
    covers,draft=check_art(file(spec["covers"]),source_sha,spec["title"],strict)
    need(set(spec["videos"])==set(VIEWS),"缺交付画幅")
    checks={}
    for v,ratio in VIEWS.items():
        item=spec["videos"][v]; movie=file(item["file"])
        report=load(file(item["report"]))
        if strict:
            need(not report["issues"], f"{v} 还有待核查的实片证据")
        need(sha(movie)==report["sha256"] and not any(t["severity"]=="blocker" for t in report["issues"]),
             f"{v} 复核记录过期或有阻断")
        need(report["body_frames"]==clock["frames"] and Fraction(report["fps"])==Fraction(clock["fps"]),f"{v} 正文帧数或帧率变化")
        probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",movie]))["streams"]
        video=next(t for t in probe if t["codec_type"]=="video")
        audio=next(t for t in probe if t["codec_type"]=="audio")
        w,h=video["width"],video["height"]
        need(Fraction(w,h)==Fraction(*map(int,ratio.split("x"))) and
             (not spec.get("uhd",True) or max(w,h)>=3840),f"{v} 画幅或母版尺寸错误")
        fps=Fraction(str(clock["fps"]))
        need(int(video["nb_frames"])==clock["frames"]+item.get("cover_offset",0) and
             item.get("cover_offset",0) in (0,1) and abs(float(audio["duration"])-float(video["duration"]))<=1/float(fps),
             f"{v} 帧数或声音终点错误")
        checks[v]=dict(sha256=report["sha256"],**first_frames(movie,covers[ratio]))
    need(file(spec["copy"]).is_file() and len(file(spec["copy"]).read_text().strip())>20,"本地发布文案缺失")
    if strict:
        from dialogue_review import check_review, require_source_edits
        voice=spec.get("listening",{})
        need(voice and voice.get("source_dir") and voice.get("rough_dir"),"缺原声和底片完整听审，不能交付")
        words=file(voice["source_words"]) if voice.get("source_words") else None
        origin=check_review(file(spec["source"]),file(voice["source_dir"]),"source",voice["track"],words=words)
        require_source_edits(origin,file(voice["source_dir"]),clock["edits"],words)
        check_review(file(voice["rough"]),file(voice["rough_dir"]),"rough",0,words=file(spec["clock"]),offset=0.)
        for v,item in spec["videos"].items():
            check_review(file(item["file"]),file(item["listen_dir"]),"final",0,words=file(spec["clock"]),offset=float(item.get("cover_offset",0)/fps))
    return dict(state="local_checks_passed" if strict else "screening",draft=draft,delivery_checked=strict,
                approval=False,published=False,anchors=protected,covers=list(covers),movies=checks)

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest",type=Path)
    parser.add_argument("--screening",action="store_true",help="只验收本地审看包，保留待定稿状态")
    args=parser.parse_args()
    try:
        print(json.dumps(review(args.manifest,strict=not args.screening),ensure_ascii=False,indent=2))
    except (OSError,ValueError,KeyError,TypeError,IndexError,StopIteration,subprocess.SubprocessError) as error:
        parser.exit(2,f"交付退回 {error}\n")
