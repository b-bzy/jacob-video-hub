"""Build three connected local review pages, keeping one manifest and one edition."""

import argparse
import json
import os
import re
from html import escape
from pathlib import Path
from urllib.parse import quote

from check_plan import require
from review_container import check_av, study_basis
from shadow import sha
from workflow_dependencies import lock
from workflow_project import load


def targets(manifest, folder, edition, *, check_new=True):
    root = manifest.resolve().parent
    folder = folder.resolve()
    require(
        folder.is_dir() and folder.is_relative_to(root) and folder != root,
        "请选择清单目录内的试排子目录",
    )
    require(
        isinstance(edition, str) and re.fullmatch(r"[0-9]{1,6}", edition),
        "复验编号应为数字",
    )
    paths = {
        "layout": root / ("人物窗与文稿" + edition + ".html"),
        "baseline": root / ("试剪总览" + edition + ".html"),
        "focus": folder / "对照.html",
    }
    if not check_new:
        return paths
    for item in [*paths.values(), folder / "成组核验.json", folder / "审看索引.json"]:
        require(
            not os.path.lexists(item), "审看记录已存在，保留原版并另建一组 " + item.name
        )
    return paths


def personalize(template, navigation=None):
    """Navigation is generated only for a complete local edition."""
    require(
        template.count("__NAV__") == template.count("__EDITION__") == 1,
        "页面入口占位符不符",
    )
    links = []
    suffix = ""
    if navigation:
        edition, base, rows = navigation
        suffix = " " + escape(edition)
        for label, target in rows:
            url = quote(os.path.relpath(target.resolve(), base.resolve()))
            links.append(f'<a href="{url}">{escape(label)}</a>')
    menu = (
        '<nav class="related" aria-label="同版审看">' + "".join(links) + "</nav>"
        if links
        else ""
    )
    return template.replace("__NAV__", menu).replace("__EDITION__", suffix)


def assets(root, folder, cfg):
    """All media the three pages open, including both sides of every blind pair."""
    files = {folder / "成组核验.json"}
    blind = set()
    mobile = ("vertical", "xiaohongshu")
    for case in cfg["cases"]:
        slug = case["slug"]
        if "previous" in case:
            old = root / case["previous"]["folder"]
            files.update([old / "test.json", old / "sub.json"])
            for view in mobile:
                files.update(
                    old / "preview" / view / k for k in ("局部.json", "审看.mp4")
                )
        blind.update((root / name).parent for name in case["blind"])
        counted = [
            (folder / "数量词" / (slug + "-" + mode)).exists()
            for mode in ("preview", "master")
        ]
        require(counted[0] == counted[1], "数量词试验缺一档画质")
        for i, mode in enumerate(("preview", "master")):
            source, proof = [root / name for name in case[mode]]
            files.update(
                source / k
                for k in ("test.json", "稿件核对.json", "shot.json", "runs.json")
            )
            files.add(
                source
                / ("sub.json" if (source / "sub.json").is_file() else "subtitle.json")
            )
            files.update(
                proof / k
                for k in (
                    "正文.json",
                    "复验结果.json",
                    "待审版本.json",
                    "分镜.json",
                    "任务.json",
                    "任务.lock",
                    "音效对话.json",
                )
            )
            files.update((proof / "assets").glob("beat-*.png"))
            for view in (*mobile, "horizontal"):
                files.add(source / mode / view / "审看.mp4")
                files.update(
                    proof / view / k
                    for k in ("主板与停留.json", "试剪核对.json", "试剪复核.md")
                )
                if view in mobile:
                    files.update(
                        source / mode / view / k
                        for k in ("局部.json", "版式.json", "人物窗实测.json")
                    )
            if case.get("study_source"):
                parent = root / case["study_source"][mode]
                files.update([source / "封装核对.json", parent / "test.json"])
                for v in (*mobile, "horizontal"):
                    files.add(parent / mode / v / "审看.mp4")
            ctrl = root / case["study"][i]
            files.add(ctrl / "试排摘要.json")
            for view in mobile:
                for form in ("right", "stack"):
                    files.update(
                        ctrl / view / form / k
                        for k in (
                            "审看.mp4",
                            "试排坐标.json",
                            "逐句落位.json",
                            "图文复验.json",
                            "人物复验.json",
                        )
                    )
                    for kind, sub in (
                        [("speaker", "实片"), ("counts", "数量词")]
                        if counted[i]
                        else [("speaker", "实片")]
                    ):
                        variant = folder / sub / (slug + "-" + mode)
                        files.add(variant / "收窗对照.json")
                        files.update(
                            variant / view / form / k
                            for k in (
                                "审看.mp4",
                                "逐句落位.json",
                                "动静分段.json",
                                "同帧复核.json",
                                "图文实测.json",
                                "讲者实测.json",
                            )
                        )
                        if sub == "数量词":
                            files.add(variant / view / form / "数字位置.json")
                        if i == 0:
                            blind.add(folder / "盲评" / f"{slug}-{kind}-{view}-{form}")
    for directory in blind:
        files.update(
            directory / k for k in ("A.mp4", "B.mp4", "index.html", "评后对照.json")
        )
    return files


def fingerprints(root, files):
    result = {}
    for f in sorted(files):
        require(
            f.is_file() and f.resolve().is_relative_to(root) and f.resolve() == f,
            "审看文件缺失或离开当前目录 " + str(f),
        )
        result[str(f.relative_to(root))] = sha(f)
    return result


def check_assets(root, indexed, files):
    current = fingerprints(root, files)
    changed = sorted(
        k for k in current.keys() | indexed.keys() if indexed.get(k) != current.get(k)
    )
    require(not changed, "审看文件与建页时不同 " + "、".join(changed[:6]))


def verify(manifest, folder, edition):
    """Read-only, without generating replacement material or any review decision."""
    manifest = manifest.resolve()
    folder = folder.resolve()
    root = manifest.parent
    require(folder.is_relative_to(root) and folder != root, "审看目录不在清单旁")
    record = load(folder / "审看索引.json")
    require(
        record["approval"] is False
        and record["edition"] == edition
        and record["manifest"] == sha(manifest),
        "用途、编号或试剪清单变化",
    )
    pages = targets(manifest, folder, edition, check_new=False)
    check_assets(root, record["pages"], pages.values())
    check_assets(root, record["assets"], assets(root, folder, load(manifest)))
    return {
        "edition": edition,
        "pages": len(record["pages"]),
        "assets": len(record["assets"]),
        "approval": False,
    }


def build(manifest, folder, edition):
    from focus_gallery import gallery
    from portrait_review import build as layout_page
    from rehearsal_gallery import build as baseline_page
    from rehearsal_gallery import item

    manifest = manifest.resolve()
    root = manifest.parent
    folder = folder.resolve()
    pages = targets(manifest, folder, edition)
    digest = sha(manifest)
    cfg = load(manifest)
    cases = cfg["cases"]
    require(cases, "没有试剪")
    records = {}
    for c in cases:
        slug = c["slug"]
        require(
            slug not in records and slug.isascii() and slug.isalnum(),
            "片段编号重复或无效",
        )
        records[slug] = {}
        for i, profile in enumerate(("preview", "master")):
            trial, proof = [(root / v).resolve() for v in c[profile]]
            ctrl = (root / c["study"][i]).resolve()
            require(
                all(p.is_relative_to(root) for p in [trial, proof, ctrl]),
                "清单指向试剪目录之外",
            )
            data = load(trial / "test.json")
            for view in ("vertical", "horizontal", "xiaohongshu"):
                check_av(trial / profile / view / "审看.mp4")
            basis = study_basis(root, c, profile)
            sealed = load(proof / "待审版本.json")
            require(
                data["approval"] is False
                and not data.get("golden")
                and sealed["approval"] is False
                and data["profile"] == profile
                and data["runs"] == sealed["run_ids"]
                and load(ctrl / "试排摘要.json")["basis"] == basis,
                "基准、常驻组、实片证据或运行身份不符",
            )
            records[slug][profile] = {
                "lock": data["lock"],
                "basis": sha(trial / "test.json"),
                "study_basis": basis,
                "runs": data["runs"],
                "version": sealed["version"],
            }
        item(root, c)
    links = [
        ("人物窗与文稿", pages["layout"]),
        ("收窗与对词", pages["focus"]),
        ("三画幅逐句审看", pages["baseline"]),
    ]

    def nav(name):
        return (
            edition,
            pages[name].parent,
            [(label, path) for label, path in links if path != pages[name]],
        )

    # Validate the focus groups before writing the first visible page.
    gallery(manifest, folder, preview=True)
    layout_page(manifest, pages["layout"].name, navigation=nav("layout"))
    gallery(manifest, folder, navigation=nav("focus"))
    baseline_page(
        manifest,
        pages["baseline"].name,
        related=[(label, str(path.relative_to(root))) for label, path in links[:2]],
    )
    require(
        digest == sha(manifest) == load(folder / "成组核验.json")["manifest"],
        "打包期间清单发生变化",
    )
    pages_by_name = {str(path.relative_to(root)): sha(path) for path in pages.values()}
    require(
        pages_by_name[str(pages["focus"].relative_to(root))]
        == load(folder / "成组核验.json")["page"],
        "对照页版本已变",
    )
    summary = {
        "edition": edition,
        "lock": lock(),
        "manifest": digest,
        "pages": pages_by_name,
        "assets": fingerprints(root, assets(root, folder, cfg)),
        "cases": records,
        "approval": False,
    }
    with (folder / "审看索引.json").open("x", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return pages


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("edition")
    parser.add_argument(
        "--check", action="store_true", help="只读核验当前索引、页面及关联文件"
    )
    args = parser.parse_args()
    if args.check:
        print(
            json.dumps(
                verify(args.manifest, args.folder, args.edition), ensure_ascii=False
            )
        )
    else:
        for page in build(args.manifest, args.folder, args.edition).values():
            print(page)
