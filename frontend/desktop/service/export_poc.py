"""Export only the explicitly synthetic workbook to a JSON staging payload."""
import argparse
import json
from pathlib import Path

from store import ExcelStore

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    revision, tables = ExcelStore(args.root, False).read()
    print(json.dumps({"schema": "20261225_0044-poc", "revision": revision, "tables": tables}, ensure_ascii=False))
