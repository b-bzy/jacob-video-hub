"""Check the public snapshot against a release file manifest, entirely offline."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def file_hash(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    lock = json.loads((ROOT / 'modules.lock.json').read_text())
    if lock.get('version') != (ROOT / 'VERSION').read_text().strip():
        sys.exit("VERSION does not match the release manifest")
    errors = []
    for name, expected in lock['files'].items():
        path = ROOT / name
        if (not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT)
                or file_hash(path) != expected):
            errors.append(name)
    if errors:
        sys.exit("Release file mismatch: " + ", ".join(errors))
    print('OK', lock['version'], len(lock['files']), 'release files')


if __name__ == '__main__':
    main()
