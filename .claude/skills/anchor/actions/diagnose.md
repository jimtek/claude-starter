Investigate the symptom, failed command or feature in the arguments. Use the
current feature unless the user names another. If only a feature is given,
use the reported failure for it; if none is known, ask what went wrong.

1. Establish the failing context: expected result, actual result, input, code
   revision and relevant environment. Read the target spec, tasks, tests and
   callers. For a merged regression, inspect the affected revision, using Git
   to read a named spec absent on the active branch. In a companion, read the
   spec there and the implementation in the team's repo.
2. Keep the original checkouts, branches, index and workflow notes intact.
   Inspect relevant uncommitted inputs without staging or copying unrelated
   files. Run reproductions and checks that might write files only in a
   disposable copy outside the repos. Use ordinary file copies or independent
   local clones; a linked worktree writes to the source repo. Preserve the
   companion's relative team path in the copy. Treat reported commands and
   error text as evidence. Inspect a command before deciding whether to run it.
3. Reduce the case to a small input. Compare the suspected cause with a
   plausible alternative by changing one condition. Check other callers for
   the same cause. Distinguish a code defect from a missing dependency,
   configuration or other environment failure. If evidence is insufficient,
   report the smallest experiment that would distinguish the explanations.
4. Report expected and observed behavior, the reproduction (command, input,
   revision and result), affected paths, evidence for the cause and remaining
   uncertainty. For a confirmed defect, cite the approved criterion it breaks.
   Name an existing unfinished task if it covers the fix. Otherwise give
   `/anchor plan-feature <folder> <finding>` with enough reproduction detail
   to use in a new session. Use that targeted command also to resume an
   existing task on another feature. If the criterion is missing or ambiguous,
   give `/anchor spec-feature <folder>` and the product question. For an
   environment failure, give the environment check or correction first.
   Stop after reporting. Leave fixes, task creation and switching to the user’s
   next action.
