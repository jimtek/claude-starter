"""Read the checker suite's case stream in the shell's own execution order."""
import json
import subprocess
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


def main(args):
    if args != ["--list"]:
        raise ValueError("Usage: scripts/test-check-starter.sh --list")
    for row in inventory():
        print(json.dumps(row))


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
