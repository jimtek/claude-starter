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

Start the spec-review skill with the Skill tool in a fresh context. For a clean
final review pass the absolute snapshot project, code root and spec folder,
both hashes if applicable, and the instruction to read and run checks only in
those copies. Give it no summary or opinion. Otherwise pass the live spec
folder and ask for an interim review. If it cannot start, stop.

Show the whole report unchanged. Check the returned line against its scope and
hashes. For a clean line require all tasks covered, clean snapshot inputs,
successful checks, unchanged snapshot heads and no tracked changes or new
unignored files after the checks. Recheck both original heads. If these checks
fail, report the reason and request another review. Append the exact returned
line once at the end of Reviews in the original tasks.md. Read the file again
before writing; preserve all other text. If already present, don't duplicate
it. Leave it uncommitted. Remove only the temporary checkouts you created.
