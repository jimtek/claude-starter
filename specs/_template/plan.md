# NNN: plan

Status: draft
Approval: pending

## Approach

## Files to change
One line for each file, with its full path from the repo root in backticks
first. A path that ends in `/` names a folder and each file below it.

## Test strategy
The test level for each criterion, and anything that can't be tested
automatically. Include the existing caller example below and its expected result
when a public interface changes.

## Saved data and public interfaces
Describe how older data is read, how an interrupted migration recovers and how
to test both. For a changed CLI, API or config key, name affected callers and
give an example of their current input and result. State what remains compatible
or cite the criterion for migration. Write "None" when neither is affected.

## Risks

## Decisions
For a consequential choice, give the alternatives, reason and consequences.
Link the accepted record in `docs/decisions/` after approval.

## Task sequences
One Mermaid `sequenceDiagram` per task, under a heading such as
`### T1: <task title>`. `/anchor build` adds and updates them.
