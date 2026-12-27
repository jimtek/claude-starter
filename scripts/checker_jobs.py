"""Read the checker suite's case stream in the shell's own execution order."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack
from io import StringIO
from pathlib import Path
import json
import os
import re
import signal
import subprocess
import tempfile
import sys
import unittest
import time

# Keep fixture input and output separate from the selection protocol.
STREAM = "exec 3>&1 4<&0; exec scripts/test-check-starter.sh --case-stream </dev/null"


def field(stream):
    """Read one NUL-terminated field without treating whitespace as a separator."""
    data = bytearray()
    while True:
        byte = stream.read(1)
        if not byte:
            raise ValueError("Incomplete checker inventory")
        if byte == b"\0":
            return data.decode("utf-8")
        data.extend(byte)


def inventory():
    rows = []
    with subprocess.Popen(["sh", "-c", STREAM + " >/dev/null"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        while section := field(proc.stdout):
            rows.append((len(rows) + 1, section, field(proc.stdout)))
            proc.stdin.write(b"skip\n")
            proc.stdin.flush()
        proc.stdin.close()
        # Exit 3 means the stream ended with no fixtures executed.
        if proc.wait() != 3 or not rows:
            raise ValueError("Expected a nonempty inventory without test execution")
    return rows


def positions(rows, index, count):
    if not 1 <= index <= count <= len(rows):
        raise ValueError("Expected a nonempty group I/N within the case inventory")
    return rows[index - 1::count]


def verdict(log, offset, row, started):
    position, _, name = row
    data = os.pread(log.fileno(), os.fstat(log.fileno()).st_size - offset, offset)
    lines = data.decode("utf-8", errors="replace").split("\n")
    reports = [line for line in lines if line.startswith(("  PASS  ", "  FAIL  "))]
    if len(reports) != 1 or reports[0][8:] != name:
        raise ValueError(f"Missing, duplicate or wrong result at case {position}: {name}")
    ok = reports[0].startswith("  PASS")
    details = [line for line in lines if line.startswith("        ")]
    print("\n".join([f"[{position}]{reports[0]}", *details]), flush=True)
    return ok, time.monotonic() - started


def run_group(proc, log, rows, index, count):
    expected = {row[0] for row in positions(rows, index, count)}
    results = {}
    active = None
    try:
        for row in rows:
            section = field(proc.stdout)
            name = field(proc.stdout)
            if (section, name) != row[1:]:
                raise ValueError(f"Inventory changed at case {row[0]}")
            if active:
                results[active[0]] = verdict(log, offset, active, started)
            active = row if row[0] in expected else None
            if active:
                offset = os.fstat(log.fileno()).st_size
                started = time.monotonic()
            proc.stdin.write(b"run\n" if active else b"skip\n")
            proc.stdin.flush()
        if field(proc.stdout):
            raise ValueError("Unexpected additional case")
        if active:
            results[active[0]] = verdict(log, offset, active, started)
    finally:
        proc.stdin.close()
    status = proc.wait()
    failed = sum(not ok for ok, _ in results.values())
    if results.keys() != expected or status != int(bool(failed)):
        raise ValueError(f"Inconsistent checker results (exit {status})")
    print(f"Group {index}/{count}: {len(results)} cases, {failed} failed", flush=True)
    return results


def stop(procs):
    # Each child leads a private session, including the case's shell and Git.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for proc in procs:
            # On macOS an exited, unreaped group leader can make killpg
            # report EPERM. Reap it first, but still signal any descendants.
            proc.poll()
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                pass
        if sig == signal.SIGTERM:
            time.sleep(0.15)


def run(rows, indices, count):
    started = time.monotonic()
    interrupted = False

    def cancel(*_):
        nonlocal interrupted
        interrupted = True

    signal.signal(signal.SIGTERM, cancel)
    signal.signal(signal.SIGINT, cancel)
    expected = set()
    results = {}
    workers = {}
    with ExitStack() as stack:
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=len(indices)))
        try:
            for i in indices:
                if interrupted:
                    break
                expected.update(row[0] for row in positions(rows, i, count))
                label = f"Group {i}/{count}"
                print(f"{label} starting", file=sys.stderr, flush=True)
                scratch = stack.enter_context(tempfile.TemporaryDirectory())
                log = stack.enter_context(tempfile.TemporaryFile())
                proc = stack.enter_context(subprocess.Popen(
                    ["sh", "-c", STREAM + " >&2"], stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=log, start_new_session=True,
                    env=dict(os.environ, TMPDIR=scratch)))
                workers[pool.submit(run_group, proc, log, rows, i, count)] = (label, proc)
            while workers and not interrupted:
                done, _ = wait(workers, timeout=0.2, return_when=FIRST_COMPLETED)
                for future in done:
                    label, proc = workers[future]
                    try:
                        batch = future.result()
                    except (ValueError, OSError) as error:
                        raise ValueError(f"{label}: {error}") from error
                    if results.keys() & batch.keys():
                        raise ValueError(f"{label}: duplicate results")
                    results.update(batch)
                    del workers[future]
            if interrupted:
                print("Interrupted: " + ", ".join(label for label, _ in workers.values()),
                      file=sys.stderr)
                return 130
        finally:
            if workers:
                stop([proc for _, proc in workers.values()])
                wait(workers)
    if not results or results.keys() != expected:
        raise ValueError("Incomplete checker run")
    failed = sum(not ok for ok, _ in results.values())
    print(f"{len(results)} cases, {failed} failed, elapsed {time.monotonic() - started:.2f}s")
    print("Slowest cases:")
    for pos in sorted(results, key=lambda k: results[k][1], reverse=True)[:5]:
        print(f"  {results[pos][1]:.2f}s  {pos}  {rows[pos-1][2]}")
    return int(bool(failed))


def python_cases(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from python_cases(test)
        else:
            yield test


def python_batch(names):
    """Load a fixture group once in its own worker and report actual starts."""
    started = []

    class Result(unittest.TextTestResult):
        def startTest(self, test):
            started.append(test.id())
            super().startTest(test)

    output = StringIO()
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    result = unittest.TextTestRunner(stream=output, verbosity=2, resultclass=Result).run(suite)
    ok = result.wasSuccessful() and not result.skipped and started == names
    failures = len(result.failures) + len(result.errors) + len(result.unexpectedSuccesses) + len(result.skipped)
    return started, failures if ok else max(1, failures), output.getvalue()


def python_worker(directory):
    """Run one worker's fixture groups and publish a receipt only on completion."""
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    root = Path(directory)
    completed = []
    failed = 0
    try:
        for names in json.loads((root / "groups").read_text()):
            started, errors, output = python_batch(names)
            print(output, end="", flush=True)
            completed.extend(started)
            failed += errors
        (root / "result").write_text(json.dumps([completed, failed]))
    except KeyboardInterrupt:
        # The supervisor signals the whole session. Reap terminated children
        # before exiting, even in containers without a separate init process.
        try:
            while True:
                os.wait()
        except ChildProcessError:
            raise SystemExit(130)


def python_pool(batches, workers, root):
    """Retain process handles and scratch ownership until all children exit."""
    interrupted = False

    def cancel(*_):
        nonlocal interrupted
        interrupted = True

    completed = []
    failed = 0
    size = min(workers, len(batches))
    active = {}
    with ExitStack() as stack:
        for sig in (signal.SIGTERM, signal.SIGINT):
            stack.callback(signal.signal, sig, signal.signal(sig, cancel))
        try:
            for index in range(size):
                if interrupted:
                    break
                scratch = stack.enter_context(tempfile.TemporaryDirectory())
                directory = Path(scratch)
                (directory / "groups").write_text(json.dumps(batches[index::size]))
                command = ("import sys; sys.path.insert(0, sys.argv[1]); "
                           "from checker_jobs import python_worker; python_worker(sys.argv[2])")
                proc = subprocess.Popen([sys.executable, "-B", "-c", command, root, scratch],
                                        env=dict(os.environ, TMPDIR=scratch, TMP=scratch, TEMP=scratch),
                                        stdin=subprocess.DEVNULL, start_new_session=True)
                active[proc] = directory
            while active and not interrupted:
                for proc, directory in list(active.items()):
                    status = proc.poll()
                    if status is None:
                        continue
                    if status or not (directory / "result").is_file():
                        raise ValueError(f"Incomplete Python worker (exit {status})")
                    names, errors = json.loads((directory / "result").read_text())
                    completed.extend(names)
                    failed += errors
                    del active[proc]
                if active:
                    time.sleep(0.02)
        finally:
            if active:
                stop(active)
                for proc in active:
                    proc.wait()
        if interrupted:
            raise SystemExit("Interrupted: incomplete Python suite")
    return completed, failed


def run_python_suite(script, workers):
    """Run one candidate suite. The caller supplies the shared worker limit."""
    script = Path(script)
    root = Path.cwd() / "scripts"
    if (workers < 1 or script.resolve(strict=True) != root / script.name
            or script.parent.resolve() != root or script.suffix != ".py"):
        raise ValueError("Expected a test file in the current checkout and a positive worker count")
    sys.path.insert(0, str(root))
    loader = unittest.TestLoader()
    suite = loader.discover(str(root), pattern=script.name)
    cases = list(python_cases(suite))
    expected = [case.id() for case in cases]
    if loader.errors or not expected or len(set(expected)) != len(expected):
        raise ValueError(f"Invalid candidate test discovery: {loader.errors or expected}")

    batches = {}
    for case in cases:
        cls = type(case)
        module = sys.modules[cls.__module__]
        if Path(module.__file__).resolve() != script.resolve():
            raise ValueError("Test imported from outside the selected suite")
        if any(hasattr(module, hook) for hook in ("setUpModule", "tearDownModule", "load_tests")):
            batches = {"module": expected}
            break
        shared = any(getattr(getattr(cls, attr), "__func__", None) is not getattr(unittest.TestCase, attr).__func__
                     for attr in ("setUpClass", "tearDownClass"))
        batches.setdefault(cls if shared else case.id(), []).append(case.id())

    start = time.monotonic()
    completed, failed = python_pool(list(batches.values()), workers, root)
    if sorted(completed) != sorted(expected):
        raise ValueError("Incomplete candidate suite, check test discovery and fixture errors")
    print(f"Controller: {len(expected)} tests, {failed} failed")
    print(f"{script.name}: elapsed {time.monotonic() - start:.2f}s")
    return bool(failed)


def main(args):
    if args == ["--list"]:
        for row in inventory():
            print(json.dumps(row))
        return 0
    if len(args) == 2:
        option, value = args
        if option == "--shard" and re.fullmatch(r"[1-9][0-9]*/[1-9][0-9]*", value):
            i, count = map(int, value.split("/"))
            return run(inventory(), [i], count)
        if option == "--jobs" and re.fullmatch(r"[1-9][0-9]*", value):
            count = int(value)
            rows = inventory()
            if count > len(rows):
                raise ValueError("More workers than checker cases")
            return run(rows, range(1, count + 1), count)
    raise ValueError("Usage: scripts/test-check-starter.sh --list | --shard I/N | --jobs N")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
