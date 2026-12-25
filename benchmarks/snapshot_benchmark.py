"""Measure repeated snapshot analysis on a synthetic Python project.

Run from the repository root, for example:
    python -m benchmarks.snapshot_benchmark --files 10000 50000 --workers 8
"""

import argparse
from pathlib import Path
import tempfile
from threading import Lock
from time import perf_counter
from unittest.mock import patch

from vibeguard.analyzer import CodeAnalyzer
from vibeguard.snapshot import SnapshotEngine


def _create_project(root: Path, file_count: int) -> None:
    source_dir = root / "src"
    source_dir.mkdir()
    for index in range(file_count):
        content = (
            f"def calculate_{index}(value):\n"
            f"    if value > {index}:\n"
            f"        return value + {index}\n"
            "    return 0\n"
        )
        (source_dir / f"module_{index:06}.py").write_text(content, encoding="utf-8")


def _measure(file_count: int, workers: int) -> dict:
    with tempfile.TemporaryDirectory(prefix="vibeguard-benchmark-") as temporary:
        root = Path(temporary)
        _create_project(root, file_count)
        engine = SnapshotEngine(str(root))
        original_analyze = CodeAnalyzer.analyze_file
        call_count = 0
        count_lock = Lock()

        def counted_analyze(filepath, content):
            nonlocal call_count
            with count_lock:
                call_count += 1
            return original_analyze(filepath, content)

        with patch("vibeguard.snapshot.CodeAnalyzer.analyze_file", side_effect=counted_analyze):
            started = perf_counter()
            first = engine.create_snapshot(max_workers=workers)
            first_seconds = perf_counter() - started
            first_calls = call_count

            started = perf_counter()
            repeated = engine.create_snapshot(max_workers=workers)
            repeated_seconds = perf_counter() - started
            repeated_calls = call_count - first_calls

        if first.total_files != file_count or repeated.total_files != file_count:
            raise RuntimeError("Snapshot did not include every generated file")
        return {
            "files": file_count,
            "workers": workers,
            "first_seconds": round(first_seconds, 3),
            "repeated_seconds": round(repeated_seconds, 3),
            "first_analyzed": first_calls,
            "repeated_analyzed": repeated_calls,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", type=int, nargs="+", default=[10000])
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.workers < 1 or any(count < 1 for count in args.files):
        parser.error("--workers and every --files value must be positive")

    for count in args.files:
        print(_measure(count, args.workers))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
