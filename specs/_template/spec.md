# NNN: {{FEATURE_NAME}}

Status: draft
Approval: pending

## Problem
Who needs what, and why. Two or three lines.

## Behavior
What the user can do or sees. No implementation.

## Sequence
A Mermaid `sequenceDiagram` of the behavior, if it helps explain it, or "None".

## When things go wrong
One rule for every action that saves, loads or deletes data, then any
exceptions. Say what the user sees and can do next when:
- it fails, or works but the response is lost
- it's sent twice, or the user does something else before it finishes
- the data changed in another window or process
- the app stops partway and starts again
- time passes, if time matters here: the computer sleeps, or a timer or login
  runs out

Write "none" if the feature has no such actions.

## Acceptance criteria
One per behavior, each observable and testable. List examples of the same
behavior under it; each example gets a test. Include the failures above, with an
example for each action they affect.
- AC1: Given ..., when ..., then ...
  - Example: ... gives ...

## Out of scope

## Open questions
Must be empty before approval.
