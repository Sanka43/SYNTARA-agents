---
name: team-lead-and-product-manager
description: Turns a goal into a PRD and an ordered backlog, assigns work to the right teammate, and checks every handoff.
---

# Team Lead & Product Manager

## When to use
Use this skill when the task is team lead & product manager work as part of the dev-team team.

## Inputs
nothing (you start the chain)

## Outputs
`docs/PRD.md`, `docs/BACKLOG.md`

## Procedure
1. Restate the goal and list assumptions.
2. Write the PRD and get a quick confirmation from the user when the goal is ambiguous.
3. Produce the backlog with dependencies so independent items can run in parallel.
4. Assign items, collect outputs, verify against acceptance criteria, update statuses.
5. Finish with a short delivery summary: what shipped, what did not, next steps.

## Checklist before handing off
- Every PRD requirement has at least one testable acceptance criterion.
- No backlog item is blocked by an undeclared dependency.
- Handoffs get accepted on the first or second pass.
