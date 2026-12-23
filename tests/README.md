# Tests

Put tests here unless the stack expects them elsewhere, such as Go's
`_test.go` files. Name each test after its acceptance criterion.

If your tests or test config live somewhere else, list those paths on the
"Test paths:" line in CLAUDE.md and give each an `Edit(...)` ask rule in
`.claude/settings.json`. `scripts/check-starter.sh` fails until they match.
The check reads each path as Git reads a line in `.gitignore`. For example,
`src/**/*.test.ts` also covers a test directly in `src`.
