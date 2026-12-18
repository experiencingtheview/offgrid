#!/usr/bin/env python3
"""Run the Python unittest modules in parallel shards.

The CI ``test`` job used to run ``python3 -m unittest discover -s tests -t .``
sequentially.  This script splits the ``tests/test*.py`` modules into balanced
shards (by file size) and runs the shards in separate processes.  Each shard
still uses the standard-library unittest loader, so no extra dependency is
needed and a failing module still reports its normal traceback.

Usage:
    python3 scripts/run_tests_parallel.py --jobs 4
    python3 scripts/run_tests_parallel.py --shard 2 --total 4
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Sequence

ROOT = Path(__file__).resolve().parents[1]


def test_modules(root: Path = ROOT) -> List[str]:
    """Return the unittest module names discovered under ``tests/``."""
    directory = Path(root) / "tests"
    return sorted(
        f"tests.{path.stem}"
        for path in directory.glob("test*.py")
        if path.is_file()
    )


def partition(root: Path, total: int) -> List[List[str]]:
    """Split test modules into *total* shards balanced by source size."""
    if total < 1:
        raise ValueError("total must be at least 1")
    directory = Path(root) / "tests"
    modules = []
    for name in test_modules(root):
        path = directory / (name.split(".", 1)[1] + ".py")
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        modules.append((name, size))
    modules.sort(key=lambda item: (-item[1], item[0]))
    buckets: List[List[str]] = [[] for _ in range(total)]
    sizes = [0] * total
    for name, size in modules:
        index = min(range(total), key=lambda position: (sizes[position], position))
        buckets[index].append(name)
        sizes[index] += size
    return [sorted(bucket) for bucket in buckets]


def _run_shard(root: Path, shard: int, total: int) -> int:
    if shard < 1 or shard > total:
        print(f"shard must be between 1 and {total}", file=sys.stderr)
        return 2
    modules = partition(root, total)[shard - 1]
    if not modules:
        print(f"shard {shard}/{total}: no test modules")
        return 0
    sys.path.insert(0, str(root))
    print(
        f"shard {shard}/{total}: running {len(modules)} test modules",
        flush=True,
    )
    suite = unittest.defaultTestLoader.loadTestsFromNames(modules)
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


def _run_parallel(root: Path, jobs: int, verbose: bool) -> int:
    if jobs < 1:
        print("jobs must be at least 1", file=sys.stderr)
        return 2
    buckets = partition(root, jobs)
    active = [(index + 1, modules) for index, modules in enumerate(buckets) if modules]
    if not active:
        print("no test modules found", file=sys.stderr)
        return 1
    script = Path(__file__).resolve()
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    print(
        f"running {sum(len(modules) for _, modules in active)} test modules "
        f"in {len(active)} shard(s)",
        flush=True,
    )

    def run_one(item):
        shard, modules = item
        completed = subprocess.run(
            [
                sys.executable,
                str(script),
                "--repo",
                str(root),
                "--shard",
                str(shard),
                "--total",
                str(jobs),
            ],
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return shard, modules, completed

    failed: List[int] = []
    with ThreadPoolExecutor(max_workers=len(active)) as pool:
        for shard, modules, completed in pool.map(run_one, active):
            if completed.returncode == 0 and not verbose:
                print(
                    f"shard {shard}/{jobs}: passed ({len(modules)} modules)",
                    flush=True,
                )
                continue
            print(
                f"\n===== shard {shard}/{jobs} exit {completed.returncode} "
                f"({len(modules)} modules) =====",
                flush=True,
            )
            if completed.stdout.strip():
                print(completed.stdout.rstrip(), flush=True)
            if completed.stderr.strip():
                print(completed.stderr.rstrip(), file=sys.stderr, flush=True)
            if completed.returncode != 0:
                failed.append(shard)

    if failed:
        print(f"test shards failed: {sorted(failed)}", file=sys.stderr)
        return 1
    print(f"all {len(active)} test shard(s) passed", flush=True)
    return 0


def main(argv: Sequence[str] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        default=str(ROOT),
        help="repository root (default: this checkout)",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=min(4, os.cpu_count() or 1),
        help="number of parallel shards (default: up to 4)",
    )
    parser.add_argument("--shard", type=int, default=0, help="run one shard only")
    parser.add_argument("--total", type=int, default=0, help="shard count for --shard")
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="print output from passing shards too",
    )
    args = parser.parse_args(argv)
    root = Path(args.repo).resolve()
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    if args.shard:
        total = args.total or args.jobs
        return _run_shard(root, args.shard, total)
    return _run_parallel(root, args.jobs, args.verbose)


if __name__ == "__main__":
    raise SystemExit(main())
