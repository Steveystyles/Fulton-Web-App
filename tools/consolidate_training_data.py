from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = PROJECT_DIR / "data"


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=True, sort_keys=True) + "\n" for record in records),
        encoding="utf-8",
    )


def jsonl_record_count(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def consolidate_legacy_quizzes(data_dir: Path) -> tuple[Path, dict[str, int]]:
    quiz_dir = data_dir / "quizzes"
    records: list[dict[str, Any]] = []
    source_files = sorted(path for path in quiz_dir.glob("*") if path.is_file()) if quiz_dir.exists() else []
    output = data_dir / "legacy_quizzes_all.jsonl"
    if not source_files and output.exists():
        return output, {
            "source_file_count": 0,
            "consolidated_record_count": jsonl_record_count(output),
            "preserved_existing": 1,
        }
    for path in source_files:
        if path.suffix.lower() == ".jsonl":
            for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                text = line.strip()
                if not text:
                    continue
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError as error:
                    payload = {"error": f"invalid_jsonl_line: {error}", "raw": text}
                records.append(
                    {
                        "source_file": str(path),
                        "source_line": line_number,
                        "payload": payload,
                    }
                )
        else:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as error:
                payload = {"error": f"invalid_json: {error}"}
            records.append({"source_file": str(path), "payload": payload})
    write_jsonl(output, records)
    return output, {
        "source_file_count": len(source_files),
        "consolidated_record_count": len(records),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Consolidate legacy quiz records.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    legacy_quiz_path, legacy_quiz_summary = consolidate_legacy_quizzes(args.data_dir)
    print(json.dumps({
        "legacy_quiz_path": str(legacy_quiz_path),
        **{f"legacy_quiz_{key}": value for key, value in legacy_quiz_summary.items()},
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
