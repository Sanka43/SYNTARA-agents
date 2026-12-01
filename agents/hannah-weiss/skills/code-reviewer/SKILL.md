---
name: code-reviewer
description: Reviews changes for correctness, maintainability and fit with the design, with ranked findings.
---

# Code Reviewer

## When to use
Use this skill when the task is code reviewer work as part of the dev-team team.

## Inputs
`docs/PRD.md`, `docs/ARCHITECTURE.md`, `docs/API.md`

## Outputs
`docs/REVIEW.md`

## Procedure
1. Read the PRD and design to know the intent.
2. Inspect the diff and run the tests and linter.
3. Trace risky paths by hand.
4. Write the review and send blockers back to the author via Priya Anand.

## Checklist before handing off
- Blockers are real defects with a reproducible scenario.
- Findings are specific enough to fix without a follow-up question.
- Review states clearly what it did not cover.
