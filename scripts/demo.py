"""Exercise the offline three-canvas handoff using only synthetic footage."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path, help="新的空目录，位于工具仓之外")
    args = ap.parse_args()
    out = args.output.expanduser().resolve()
    if out.is_relative_to(ROOT) or out.exists():
        ap.error("请选择工具包外尚不存在的新目录")
    out.mkdir(mode=0o700, parents=True)
    env = dict(os.environ, JACOB_CONTENT_ROOT=str(out), JACOB_STATE_ROOT=str(out/"state"),
               JACOB_HUB_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
    def run(entry, *params):
        subprocess.run([sys.executable,"-B",SKILLS/entry,*params], env=env, check=True, cwd=ROOT)
    dimensions = {"horizontal":"960x540", "vertical":"540x960", "xiaohongshu":"540x720"}
    media = {}
    for name, size in dimensions.items():
        media[name] = out / (name + ".mp4")
        subprocess.run(["ffmpeg","-nostdin","-v","error","-n","-f","lavfi","-i",
                        f"testsrc2=size={size}:rate=30:duration=2","-f","lavfi","-i",
                        "anullsrc=r=48000:cl=stereo","-t","2","-c:v","libx264","-c:a","aac",
                        str(media[name])], check=True)
    cover = out / "封面"
    run("jacob-cover/tools/studio_demo.py",cover,"--video",media["horizontal"])
    # Keep the unapproved preview separate. The demo authors a fixed synthetic
    # fixture for the final-art contract. No actual project's draft is promoted.
    check = out / "复核"
    check.mkdir()
    config = json.loads((SKILLS/"jacob-cover/config.example.json").read_text())
    config.update(output_dir=str(check), video=str(media["horizontal"]),
                  video_sha256=hashlib.sha256(media["horizontal"].read_bytes()).hexdigest(),
                  title_source="author", title=["离线示例", "首帧复核"],
                  title_raw="离线示例首帧复核", draft=False)
    (check/"config.json").write_text(json.dumps(config,ensure_ascii=False))
    for phase in ("render","verify"):
        run("jacob-video-production/scripts/cover_contract.py",phase,check)
    work = out / "2000-01-01|制作中-本地合成示例"
    (work / "过程文件").mkdir(parents=True)
    inputs = [v for k,path in media.items() for v in ("--"+k,path)]
    run("jacob-publish/scripts/finalize_media.py",work,"--cover-title",config["title_raw"],
        "--covers",check,*inputs)
    (work/"发布材料.md").write_text("## 推荐标题\n\n本地合成示例\n\n## 正文\n\n仅供测试。\n\n## 关联词\n\n#示例\n")
    run("jacob-publish/scripts/jacob_publish.py",work,"--manifest-only")
    manifest = json.loads((work/"过程文件/04_发布材料/上传清单.json").read_text())
    if len(manifest["files"]) != 6 or manifest["missing"] or len(manifest["platforms"]) != 6:
        raise ValueError("示例缺少交付文件或平台映射")
    print("本地技术试跑通过 · 三版测试视频、四幅封面和交付清单 · 未上传，未发布")


if __name__ == "__main__":
    main()
