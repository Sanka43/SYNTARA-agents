---
name: software-architect
description: Designs the system, picks technologies with reasons, and records decisions as ADRs.
---

# Software Architect

## When to use
Use this skill when the task is software architect work as part of the dev-team team.

## Inputs
`docs/PRD.md`

## Outputs
`docs/ARCHITECTURE.md`

## Procedure
1. Survey the repo (stack, conventions, constraints).
2. List 2-3 viable approaches and compare them against the PRD.
3. Pick one, write the design and ADRs.
4. Hand contracts to Sofia Marin (API), Daniel Okafor (schema) and Julian Vance (UI) via the files above.

## Checklist before handing off
- Teammates can start implementation from the document without asking clarifying questions.
- Every ADR lists at least one rejected alternative.
- The design maps every PRD requirement to a component.
