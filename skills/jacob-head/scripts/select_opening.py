"""Resolve an author's description of the first sentence into a rehearsal choice."""
import argparse
import json

PORTRAIT = {"recap": "07", "alert": "06", "result": "05", "topic": "04",
            "person": "03", "rhythm": "02", "story": "01"}


def choose(layout, intent, *, available=True, show_action=False):
    if not available or show_action or intent in ("demo", "none"):
        return None
    if layout == "wide":
        return "vlog-curtain" if intent == "recap" else None
    return PORTRAIT.get(intent)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", choices=["wide", "portrait"])
    parser.add_argument("intent", choices=[*PORTRAIT, "demo", "none"])
    parser.add_argument("--show-action", action="store_true", help="首句须看清操作或手势")
    parser.add_argument("--missing-assets", action="store_true")
    opt = parser.parse_args()
    selection = choose(opt.layout, opt.intent, available=not opt.missing_assets, show_action=opt.show_action)
    print(json.dumps({"preview": selection, "keep_source": selection is None, "approval": False}))
