"""Read the checker suite's case stream in the shell's own execution order."""
import json
import re
import subprocess
import tempfile
import sys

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


def shard(rows, index, count):
    assigned = positions(rows, index, count)
    expected = {position for position, _, _ in assigned}
    # The harness writes normal output through stderr. A file avoids filling a
    # pipe while waiting for the next selection request on stdout.
    with tempfile.TemporaryFile() as log:
        with subprocess.Popen(["sh", "-c", STREAM + " >&2"], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=log) as proc:
            for position, section, name in rows:
                if (field(proc.stdout), field(proc.stdout)) != (section, name):
                    raise ValueError(f"Inventory changed at case {position}")
                proc.stdin.write(b"run\n" if position in expected else b"skip\n")
                proc.stdin.flush()
            if field(proc.stdout):
                raise ValueError("Unexpected additional case")
            proc.stdin.close()
            status = proc.wait()
        log.seek(0)
        output = log.read().decode("utf-8", errors="replace")
    results = []
    for line in output.split("\n"):
        if line.startswith(("  PASS  ", "  FAIL  ")):
            i = len(results)
            if i >= len(assigned) or line[8:] != assigned[i][2]:
                raise ValueError(f"Unexpected result in group {index}/{count}: {line}")
            results.append(line.startswith("  PASS"))
            print(f"[{assigned[i][0]}]{line}")
        elif line.startswith("        "):
            print(line)
    if len(results) != len(assigned) or status != int(not all(results)):
        raise ValueError(f"Incomplete or inconsistent results for group {index}/{count} (exit {status})")
    print(f"Group {index}/{count}: {len(results)} cases, {results.count(False)} failed")
    return status


def main(args):
    if args == ["--list"]:
        for row in inventory():
            print(json.dumps(row))
        return 0
    if len(args) == 2 and args[0] == "--shard" and re.fullmatch(r"[1-9][0-9]*/[1-9][0-9]*", args[1]):
        return shard(inventory(), *map(int, args[1].split("/")))
    raise ValueError("Usage: scripts/test-check-starter.sh --list | --shard I/N")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
