"""Resolve the configured user workspace without mixing it into the checkout."""
import os
from contextlib import redirect_stdout
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
from hub import HUB, read_config, DEFAULT_STATE, check_update
from argparse import Namespace


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage: python3 -B scripts/run.py <skill script or hub_v2/run.py> [args ...]")
    if sys.argv[1] == "hub_v2/run.py":
        # The public pipeline must check the independently supplied release digest
        # and the entire package before importing any of its processing code.
        return subprocess.call([sys.executable, "-I", "-B", str(HUB / "hub_v2/run.py"), *sys.argv[2:]])
    command = (HUB / sys.argv[1]).resolve()
    if command.suffix != ".py" or not command.is_file() or not command.is_relative_to(HUB / "skills"):
        sys.exit("仅运行当前工具包 skills 目录中的 Python 脚本")
    try:
        config = read_config()
    except (OSError, ValueError):
        sys.exit("无法读取本地配置，请先运行 doctor")
    with redirect_stdout(sys.stderr):
        check_update(Namespace(quiet=True, offline=False))
    env = dict(os.environ, JACOB_HUB_UPDATE_CHECKED="1")
    env.setdefault("JACOB_STATE_ROOT", config.get("state_root", str(DEFAULT_STATE)))
    if config.get("content_root"):
        env.setdefault("JACOB_CONTENT_ROOT", config["content_root"])
    return subprocess.call([sys.executable, "-B", str(command), *sys.argv[2:]], env=env)


if __name__ == "__main__":
    sys.exit(main())
