# Review guide

What a review of this project must look for. `/spec-review` has the method and
reads this file. `/kickoff` fills it in and `/retro` adds to it. Keep it under 40
lines, and leave out anything a linter or test can catch.

## What failure looks like here
{{WORST_FAILURES}}

## High-risk code
{{HIGH_RISK_PATHS}}

## Always check
For each action that saves, loads or deletes data, what happens when:
- it fails, or works but the response is lost
- it's sent twice, or the user does something else before it finishes
- the data changed in another window or process
- the app stops partway and starts again

Afterwards, the screen must match what's saved, show no old error and leave the
user a way forward.

## Skip
Generated files and lock files.

## Seen before
Problems that got past a review, one line each.
