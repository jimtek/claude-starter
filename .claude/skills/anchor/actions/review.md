Resolve the requested feature folder, or use "Spec:" in CLAUDE.md. For an
interim review, pass the folder to the spec-review skill as usual. Only this
outer action saves the review result.

For a final review, check the status of the project and, in a companion, the
team's repo. Commit feature inputs and earlier review history before a clean
final review. If feature work is uncommitted, offer an interim review or stop
for the user to finish the work. Leave unrelated edits alone. If unsure, ask.
Then check the merge with `scripts/merge_check.py`, as "Checking the merge
before the final review" in docs/workflow.md says. Stop where it says to stop:
no final review runs. After a merge, review the merged commit.
For committed final work run `python3 scripts/pr_candidate.py snapshot
<new-directory>` outside both repos. Inspect the returned roots and hashes.
Use locked dependencies in the temporary checkouts when required. Check that
the runner and imports resolve to those copies. Stop if they use live inputs.

Use the application handling this request to select the reviewer. An installed
CLI or the model name in the conversation does not identify the host.

- Claude Code: invoke the forked spec-review skill with the Skill tool.
- Codex: use spawn_agent with fork_turns=none and omit the model override so the reviewer inherits the caller's model.
- Antigravity: start a fresh reviewer with Google Gemini 4 Carbon, even when the caller uses another model.
  From the review project root, use `agy models` to find the exact Carbon model ID.
  Start `agy --model "$carbon_id" -p "$review_request"`. For a separate code
  root include `--add-dir "$code_root"`. Use a new conversation with the
  existing permissions. If Carbon is unavailable, report that failure.

On each host give the reviewer the project's `.claude/skills/spec-review/SKILL.md`
and ask it to follow that skill and return the whole report. Use the skill from
the snapshot project for final reviews. Pass the absolute snapshot project,
code root and spec folder, both hashes if applicable, and the instruction to
read and run checks only in those copies. For an interim review pass the live
project, code root and spec folder and request an interim review. Give the
reviewer no chat history, summary or opinion. Wait for the report.

If the host is unknown, the selected reviewer fails, or the report is missing,
report the reason and stop without trying another host or model.
Leave Reviews untouched on failure. Remove the temporary checkouts you created.

Show the whole report unchanged. Check the returned line against its scope and
hashes. For a clean line require all tasks covered, clean snapshot inputs,
successful checks, unchanged snapshot heads and no tracked changes or new
unignored files after the checks. Recheck both original heads. If these checks
fail, report the reason and request another review. Append the exact returned
line once at the end of Reviews in the original tasks.md. Read the file again
before writing; preserve all other text. If already present, don't duplicate
it. Leave it uncommitted. Remove only the temporary checkouts you created.
