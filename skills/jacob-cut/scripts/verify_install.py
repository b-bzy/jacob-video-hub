"""Verify one candidate installation and optionally rerun its nine isolated test suites."""

import argparse
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

from check_plan import ERRORS, require
from package_modules import NAMES, check
from partner_trial import RELEASES, package
from resume import choose
from workflow_dependencies import BASE, lock
from workflow_project import save


def interpreter(value):
    # Resolving a venv's python symlink would drop its site-packages.
    supplied = Path(value).expanduser()
    if supplied.is_file() or supplied.parent != Path("."):
        return supplied.absolute()
    binary = shutil.which(str(supplied))
    return Path(binary).absolute() if binary else supplied.absolute()


def inspect():
    pin = lock()
    if (BASE / ".git").exists():
        require(pin["commit"], "候选工作树有本地修改或无法识别。请使用干净副本")
    resolved, kind = choose(pin)
    require(resolved.samefile(BASE), "本安装无法定位自己的引擎")
    check()
    rooms = {}
    for name, release in RELEASES.items():
        home, files = package(name)
        rooms[name] = {"release": release, "files": len(files), "directory": str(home)}
    return {"cut": pin, "match": kind, "engine": str(resolved), "partners": rooms}


def targets(state, python):
    yield BASE, "scripts", sys.executable
    for key in (*NAMES, "broll"):
        yield BASE / "modules" / ("jacob-" + key), "tests", sys.executable
    for key in RELEASES:
        yield (
            Path(state["partners"][key]["directory"]),
            "tests",
            (python if key == "head" else sys.executable),
        )


# Keep sys.path, test discovery and imported modules separate for every package.
RUN = """
import json, platform, sys, unittest
suite = unittest.defaultTestLoader.discover(sys.argv[1])
r = unittest.TextTestRunner().run(suite)
print(json.dumps(dict(tests=r.testsRun, errors=len(r.errors), failures=len(r.failures),
                      skipped=len(r.skipped), expected_failures=len(r.expectedFailures),
                      unexpected_successes=len(r.unexpectedSuccesses), python=platform.python_version(),
                      passed=bool(r.testsRun and r.wasSuccessful() and not r.skipped
                                  and not r.expectedFailures))))
"""


def suite(home, tests, python, output):
    start = time.monotonic()
    result = subprocess.run(
        [python, "-B", "-c", RUN, tests], cwd=home, capture_output=True, text=True
    )
    if output:
        (output / (home.name + ".log")).write_text(
            result.stdout + result.stderr, encoding="utf-8"
        )
    info = {"passed": False, "tests": 0}
    if result.returncode == 0 and result.stdout.strip():
        try:
            info = json.loads(result.stdout.strip().splitlines()[-1])
        except json.JSONDecodeError:
            pass
    if not info["passed"]:
        info["reason"] = (result.stderr or result.stdout)[-800:] or "未执行可核对的测试"
    info["seconds"] = round(time.monotonic() - start, 3)
    return info


def run(full=False, python=sys.executable, output=None):
    report = {
        "schema": 1,
        "scope": "suites" if full else "installation",
        "python": platform.python_version(),
        "approval": False,
        "delivery": False,
        "passed": False,
        "suites": {},
    }
    if output:
        output = output.resolve()
        require(
            not any(
                output.is_relative_to(BASE.parent / name)
                for name in [BASE.name, *(r["name"] for r in RELEASES.values())]
            ),
            "报告应保存在技能包外",
        )
        output.mkdir(parents=True)
    try:
        state = inspect()
        report["installation"] = state
        if full:
            for home, tests, interpreter in targets(state, python):
                name = "jacob-cut" if home == BASE else home.name
                try:
                    info = suite(home, tests, interpreter, output)
                except ERRORS as err:
                    info = {"passed": False, "tests": 0, "reason": str(err)}
                report["suites"][name] = info
                print(
                    name,
                    info["tests"],
                    "通过" if info["passed"] else "需复核",
                    file=sys.stderr,
                    flush=True,
                )
            require(inspect() == state, "核验期间安装目录或内容发生变化")
            require(
                len(report["suites"]) == 9
                and all(s["passed"] for s in report["suites"].values()),
                "有测试未运行、被跳过或失败。检查各包日志",
            )
        report["passed"] = True
    except ERRORS as err:
        report["reason"] = str(err)
    finally:
        report["tests"] = sum(s["tests"] for s in report["suites"].values())
        if output:
            save(output / "report.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--full", action="store_true", help="总控和八个专业模块的完整回归"
    )
    parser.add_argument("--head-python", type=Path, default=Path(sys.executable))
    parser.add_argument("--out", type=Path, help="新建外部目录保存报告和各模块日志")
    args = parser.parse_args()
    try:
        report = run(args.full, interpreter(args.head_python), args.out)
    except ERRORS as err:
        parser.exit(2, "安装核对失败 " + str(err) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0 if report["passed"] else 2)
