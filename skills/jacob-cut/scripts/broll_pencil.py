"""Backward-compatible v8 CLI. The standalone engine lives in the pilot package."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "modules/jacob-broll/scripts"))
from engine import broll_title
from engine.broll_pencil import *  # noqa: F403
from engine.broll_pencil import main

broll_title.WORKSPACE_FONT = Path(__file__).resolve().parents[2] / "jacob-cover/styles/guochao/font.ttf"

if __name__ == "__main__":
    main()
