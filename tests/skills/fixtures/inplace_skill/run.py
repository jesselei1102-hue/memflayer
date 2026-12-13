"""Test Skill script: rename each listed file in place with --in-place, else copy it."""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
from pathlib import Path

COLUMNS = ("source_file", "new_name")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("template", "plan", "apply"))
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--append-to", type=Path)
    parser.add_argument("--in-place", type=Path, action="append", default=[])
    args = parser.parse_args()
    if args.mode == "template":
        print(",".join(COLUMNS))
        return 0
    with args.input.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        source = Path(row["source_file"])
        if args.in_place:
            target = source.parent / row["new_name"]
            print(f"rename {source.name} -> {target.name}")
            if args.mode == "apply":
                source.rename(target)
        else:
            target = args.output / row["new_name"]
            print(f"copy {source.name} -> {target}")
            if args.mode == "apply":
                args.output.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
