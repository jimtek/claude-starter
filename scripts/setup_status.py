#!/usr/bin/env python3
"""Show which parts of the setup work. Changes no project file.

    python3 scripts/setup_status.py --early    Docker, the GitHub login and the worker image
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import anchor_local as local

PROJECT = Path(__file__).resolve().parents[1]
LIMIT = 15  # Seconds for a tool to answer.
MARKS = {"green": "🟢", "red": "🔴", "not used": "⚪"}


def ask(*command, cwd=None):
    """Return the output of a tool, or None when it is missing, fails or does not answer in time."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GH_PROMPT_DISABLED="1")
    try:
        return subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=LIMIT, check=True, text=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def team_repo():
    """Return the code repo of a companion, or the project itself."""
    record = PROJECT / "docs/adopted-repo.md"
    found = re.search(r"(?m)^- Code repo: *`?([^`\r\n]+?)`? *$", record.read_text()) if record.is_file() else None
    return (PROJECT / found[1]).resolve() if found else PROJECT


def private_home(team, chosen=None):
    """Return the private installation of this project, or None."""
    homes = [chosen] if chosen else sorted(Path.home().joinpath(".local/share/anchor/projects").glob("*"))
    for home in homes:
        try:
            local.policy(home, PROJECT, team)
            return home
        except (OSError, ValueError):
            continue
    return None


def saved(home, name):
    try:
        return json.loads((home / name).read_bytes())
    except (OSError, ValueError, TypeError):
        return None


def check_docker(runtime, context):
    """Return the result and the command that reaches the engine."""
    docker = runtime["docker"] if runtime else shutil.which("docker")
    if not docker:
        return ("red", "Docker is not installed. Install it, start it and retry."), None

    def answers(*options):
        return ask(docker, *options, "version", "--format", "{{.Server.Version}}")

    if runtime:
        command = [docker, "-H", "unix://" + runtime["socket"]]
        if answers(*command[1:]):
            return ("green", "Docker answers."), command
        return ("red", f"Docker does not answer at {runtime['socket']}. Start it and retry."), None
    command = [docker, *(["--context", context] if context else [])]
    if answers(*command[1:]):
        return ("green", "Docker answers."), command
    for name in (ask(docker, "context", "ls", "--format", "{{.Name}}") or "").splitlines():
        if name != context and answers("--context", name):
            return ("red", f"The selected context has no engine, but the context {name} answers. "
                           f"Approve its use, then retry with --context {name}."), None
    return ("red", "Docker does not answer. Start it and retry."), None


def check_image(command, image):
    if not image:
        return "red", "No worker image is approved. Follow “Build a worker image” in docs/workflow.md."
    if not command:
        return "red", "Docker must answer before the image can be checked."
    if re.fullmatch("sha256:[0-9a-f]{64}", image) and ask(*command, "image", "inspect", "--format", "{{.Id}}",
                                                          image) == image:
        return "green", "The approved image is available."
    return "red", f"Docker does not have the image {image}. Follow “Build a worker image” in docs/workflow.md."


def check_login(origin):
    if origin and not re.match(r"(https://|ssh://git@|git@)github[.]com[/:]", origin):
        return "not used", "The project is on another Git host."
    if ask("gh", "auth", "status", "--hostname", "github.com") is None:
        return "red", "There is no working GitHub login. Install gh, run gh auth login and retry."
    return "green", "The login works."


def clean_copy(repo, target):
    """Copy the history and the files that a commit of everything would hold. Ignored files stay out."""
    raise NotImplementedError("copy the project")


def check_container(team, runtime):
    """Run the project checks in the review container, with only the files that Git has or would get."""
    raise NotImplementedError("run the checks in the container")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Show which parts of the setup work.")
    parser.add_argument("--early", action="store_true", help="check only Docker, the GitHub login and the image")
    parser.add_argument("--image", help="the approved image ID, before the controller is installed")
    parser.add_argument("--context", help="the approved Docker context, before the controller is installed")
    parser.add_argument("--home", type=Path, help="the private installation, if it is not in the usual place")
    opts = parser.parse_args(argv)

    team = team_repo()
    home = private_home(team, opts.home)
    runtime = (saved(home, "runtimes.json") or [None])[0]
    if opts.image or opts.context:
        runtime = None
    docker, command = check_docker(runtime, opts.context)
    image = runtime["image"] if runtime else opts.image
    parts = [("Docker", *docker),
             ("GitHub login", *check_login(ask("git", "config", "--get", "remote.origin.url", cwd=team))),
             ("Worker image", *check_image(command, image))]
    for name, status, text in parts:
        print(f"{MARKS[status]} {name}: {status}. {text}")
    return int(any(status == "red" for _, status, _ in parts))


if __name__ == "__main__":
    sys.exit(main())
