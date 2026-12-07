Target: the arguments. It can be a file, a folder, a component, a branch, a pull
request, or a description of a change that isn't written yet.

Review for defense, and only report. Don't change files, commit, install anything,
run an exploit, or send a request to a live service. Never open or print a secret:
if a secret is in a file that Git tracks, give the file and line, not the value.

1. Choose the scope. If the target is blank, review the uncommitted changes:
   `git status --short`, `git diff HEAD`, and every new file that Git doesn't
   ignore. If `docs/adopted-repo.md` exists, check both repos. If there are no
   changes, ask me what to review, give an example such as
   `/anchor security src/auth`, and stop.
2. Read `REVIEW.md`, then the target. Follow the code that calls it and that it
   calls, as far as untrusted input or private data goes. For a change that isn't
   written yet, read the code it would touch and review the design.
3. Look for what applies to this code:
   - input that reaches a query, a command, a path, a template or a URL unchecked
   - a missing or wrong check of who the user is or what they may do
   - secrets or private data in code, logs, errors, URLs or Git
   - weak or misused cryptography, tokens, sessions or random values
   - unsafe defaults, permissions, CI settings or dependencies
   - a check and an action that another request can come between
   - text from outside that an AI model or agent treats as instructions
4. Try to prove each finding wrong: read the code that might already prevent it.
   Drop it if you succeed. Mark one that you couldn't confirm as "unconfirmed".

## Report
- **Scope:** what you reviewed, and the commit or "uncommitted changes".
- **Findings:** from most to least serious, or "No findings". For each, give the
  severity (high, medium or low), the file and line if there is one, what an
  attacker could do and what it would cost, and a suggested fix.
- **Not covered:** what you couldn't check or left out, such as dependencies,
  deployment settings or code you didn't read. No findings doesn't mean it's safe.

To fix a finding, name the next step: `/anchor chart <finding>`. This doesn't
replace `/anchor review`.
