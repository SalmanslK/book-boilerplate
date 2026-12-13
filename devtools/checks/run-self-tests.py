#!/usr/bin/env python3
"""
Runs one folder's Python self-tests in several processes, and says exactly what `unittest discover`
would: the number run, and OK or the failures.

    python devtools/checks/run-self-tests.py <folder> [--workers N]

The Book's suites (factory, checks, guard, skills) spend their time starting git and Python processes, so they are
waiting, not computing, and the machine has cores to spare: the factory suite alone was ten minutes of
a 26-minute local run, one git process after another. Each worker discovers the same tests and runs
every Nth one (round robin, so a slow class is spread over all of them); a shard that fails prints its
output. The count is checked against discovery, so a test that no shard ran fails the run, and "Ran 0
tests" fails as it does for ci-local.sh's other suites. Nothing is skipped, removed or weakened: the
same tests run, only side by side.

Exit 0 only when every shard passed, the shards together ran every discovered test, at least one was
discovered, and none was skipped (a self-test that skips proves nothing).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import unittest

DEFAULT_WORKERS = 4


def alive(pid: int) -> bool:
    """Whether a process is still running. Not os.kill(pid, 0): on Windows any signal but Ctrl-C ends the process."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def exit_when_orphaned(parent: int) -> None:
    """A shard whose runner is gone (stopped, closed, killed) stops too, instead of running on alone (Book D210)."""
    import threading

    def watch() -> None:
        while alive(parent):
            time.sleep(2)
        os._exit(143)

    threading.Thread(target=watch, daemon=True).start()


def flatten(suite: unittest.TestSuite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def discover(folder: str) -> list[unittest.TestCase]:
    sys.path.insert(0, folder)
    suite = unittest.defaultTestLoader.discover(folder, pattern="test_*.py", top_level_dir=folder)
    return sorted(flatten(suite), key=lambda test: test.id())


def work(folder: str, shard: int, workers: int, parent: int = 0) -> int:
    """One shard: every `workers`-th test of the sorted list, run in this process."""
    if parent:
        exit_when_orphaned(parent)
    tests = discover(folder)
    suite = unittest.TestSuite(test for index, test in enumerate(tests) if index % workers == shard)
    return 0 if unittest.TextTestRunner(verbosity=0).run(suite).wasSuccessful() else 1


def run_configured(workers: int) -> int:
    """No folder given: each `[commands] self_tests` folder, one after another, as ci-local.sh runs them."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    done = subprocess.run([sys.executable, os.path.join(root, "devtools", "book.py"), "config", "--json",
                           "commands.self_tests"], cwd=root, capture_output=True, text=True)
    try:
        folders = json.loads(done.stdout) if done.returncode == 0 else []
    except ValueError:
        folders = []
    if not folders:
        print("run-self-tests: no folder given, and [commands] self_tests names none (or could not be read).")
        return 2
    worst = 0
    for folder in folders:
        print(f"== {folder}")
        worst = max(worst, main([os.path.join(root, folder), "--workers", str(workers)]))
    return worst


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", nargs="?", help="the folder to run; with none, every [commands] self_tests folder")
    parser.add_argument("--workers", type=int, default=min(DEFAULT_WORKERS, os.cpu_count() or 1))
    parser.add_argument("--shard", type=int)
    parser.add_argument("--parent", type=int, default=0, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.folder is None and args.shard is None:
        return run_configured(args.workers)
    folder = os.path.abspath(args.folder)
    if args.shard is not None:
        return work(folder, args.shard, args.workers, args.parent)

    started = time.perf_counter()
    expected = len(discover(folder))
    if expected == 0:
        print(f"Ran 0 tests: discovery found none in {folder}.")
        return 1
    shards = [subprocess.Popen([sys.executable, os.path.abspath(__file__), folder, "--workers", str(args.workers),
                                "--shard", str(shard), "--parent", str(os.getpid())], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
              for shard in range(args.workers)]
    ran, skipped, failed, cut_off = 0, 0, False, []
    try:
        for index, shard in enumerate(shards):
            output = shard.communicate()[0]
            counted = re.search(r"^Ran (\d+) tests? in", output, re.M)
            skips = re.search(r"skipped=(\d+)", output)
            ran += int(counted.group(1)) if counted else 0
            skipped += int(skips.group(1)) if skips else 0
            if not counted:
                # No "Ran N tests" line: the shard never finished (stopped, crashed, killed), which says nothing of
                # the tests it had not reached. Not a test failure (Book D211).
                cut_off.append((index, shard.returncode))
                failed = True
            elif shard.returncode != 0:
                failed = True
                print(output)
    except KeyboardInterrupt:
        print("\nINTERRUPTED: stopped before every test ran; this says nothing of the tests that had not run.")
        return 130
    finally:
        for shard in shards:  # never leave a shard running behind the runner
            if shard.poll() is None:
                shard.terminate()
        for shard in shards:
            try:
                shard.wait(timeout=10)
            except subprocess.TimeoutExpired:
                shard.kill()
    for index, code in cut_off:
        print(f"INTERRUPTED: shard {index} stopped without finishing (exit code {code}); it was cut off, "
              "not a test that failed. Run again.")
    elapsed = time.perf_counter() - started
    if ran != expected and not cut_off:
        print(f"Ran {ran} tests, but discovery found {expected}: a shard did not run its tests.")
        failed = True
    if skipped:
        print(f"skipped={skipped}: a self-test must not skip.")
        failed = True
    print(f"Ran {ran} tests in {elapsed:.1f}s ({args.workers} processes) skipped={skipped}\n")
    print("FAILED" if failed else "OK")
    return 1 if failed else 0


if __name__ == "__main__":
    # UTF-8 out, so an em dash prints on a Windows console's code page too (Book D45).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
