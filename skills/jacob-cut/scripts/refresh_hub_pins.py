"""Maintainer tool. Inspect or manually refresh the audited sibling package digests."""
import argparse
from hashlib import sha256
from pathlib import Path

from workflow_dependencies import BASE, fingerprint
from delivery_handoff import PACKAGES
from partner_trial import RELEASES, MASKS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true",
                        help="only after auditing the release tree, never in a user's startup flow")
    parser.add_argument("--pair", choices=("creative", "delivery", "all"), default="all")
    opts = parser.parse_args()
    drift = []
    groups = [
        ("creative", BASE / "scripts/partner_trial.py", RELEASES),
        ("delivery", BASE / "scripts/delivery_handoff.py", PACKAGES),
    ]
    for pair, target, packages in groups:
        if opts.pair not in (pair, "all"):
            continue
        content = target.read_text(encoding="utf-8")
        for kind, info in packages.items():
            sibling = BASE.parent / ("jacob-" + kind)
            if sibling.is_symlink() or not (sibling / info["entry"]).is_file() or not (sibling / "SKILL.md").is_file():
                raise SystemExit("Missing release package " + kind)
            files = {}
            for mask in info.get("files", MASKS):
                for item in sibling.glob(mask):
                    if not item.resolve().is_relative_to(sibling) or item.is_symlink() or not item.is_file():
                        raise SystemExit("Unexpected release file " + item.name)
                    files[item.relative_to(sibling).as_posix()] = sha256(item.read_bytes()).hexdigest()
            checksum = fingerprint(files)
            if checksum != info["content"]:
                if content.count(info["content"]) != 1:
                    raise SystemExit("Ambiguous pin for " + kind)
                content = content.replace(info["content"], checksum)
                drift.append(kind)
            print(kind, checksum)
        if opts.write and content != target.read_text(encoding="utf-8"):
            target.write_text(content, encoding="utf-8")
    if drift and not opts.write:
        raise SystemExit("Release inventory changed: " + ", ".join(drift))


if __name__ == "__main__":
    main()
