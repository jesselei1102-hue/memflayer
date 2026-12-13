"""Test Skill script: copy each listed file into the output under a new name."""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
from pathlib import Path

COLUMNS = ("source_file", "new_name", "review_reason")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("template", "plan", "apply"))
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--append-to", type=Path)
    args = parser.parse_args()
    if args.mode == "template":
        print(",".join(COLUMNS))
        return 0
    with args.input.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = [name for name in COLUMNS if name not in (reader.fieldnames or [])]
        if missing:
            print(f"records.csv is missing columns: {', '.join(missing)}", file=sys.stderr)
            return 2
        rows = list(reader)
    for row in rows:
        target = args.output / row["new_name"]
        print(f"copy {row['source_file']} -> {target}")
        if args.mode == "apply":
            args.output.mkdir(parents=True, exist_ok=True)
            shutil.copy2(row["source_file"], target)
    review = [row["source_file"] for row in rows if row["review_reason"]]
    print(f"needs review: {len(review)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
